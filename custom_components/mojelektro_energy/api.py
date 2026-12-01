"""Async client for the Moj elektro API (https://docs.informatika.si/mojelektro/api/).

This module deliberately has no Home Assistant imports. It only needs an
aiohttp session, so it can later be moved to its own PyPI package, which is
what Home Assistant core requires of integrations.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

import aiohttp

API_BASE_URL = "https://api.informatika.si/mojelektro/v1"

# The API rejects ranges longer than 35 days and data older than 2 years.
MAX_RANGE_DAYS = 31
MAX_HISTORY_DAYS = 730

INTERVAL = timedelta(minutes=15)
NUM_TIME_BLOCKS = 5

# Reading quality codes have the form "<system>.<category>.<detail>" (IEC 61968-9).
QUALITY_NOT_READ = "1.5.259"
QUALITY_CATEGORY_ESTIMATED = "8"


class MojElektroError(Exception):
    """Base error for the Moj elektro API."""


class MojElektroConnectionError(MojElektroError):
    """Network problem, timeout, rate limit or server error. Retrying may help."""


class MojElektroAuthError(MojElektroError):
    """The API token is invalid or expired (HTTP 401)."""


class MojElektroAccessDeniedError(MojElektroError):
    """The token has no access to this metering point (HTTP 403)."""


class MojElektroRequestError(MojElektroError):
    """The API rejected the request or returned something we cannot parse."""


class ReadingType(StrEnum):
    """CIM reading type codes. See GET /reading-type for the full list."""

    # A+: energy taken from the grid per 15 minutes, kWh
    ENERGY_IMPORT = "32.0.2.4.1.2.12.0.0.0.0.0.0.0.0.3.72.0"
    # A-: energy delivered to the grid per 15 minutes, kWh (e.g. solar)
    ENERGY_EXPORT = "32.0.2.4.19.2.12.0.0.0.0.0.0.0.0.3.72.0"


@dataclass(frozen=True, slots=True)
class IntervalReading:
    """One 15-minute value. The API timestamps the END of the interval."""

    end: datetime
    value: Decimal
    quality_codes: tuple[str, ...]

    @property
    def start(self) -> datetime:
        """Start of the interval."""
        return self.end - INTERVAL

    @property
    def is_estimated(self) -> bool:
        """True if the value is not a final measurement and may still change."""
        return any(
            code == QUALITY_NOT_READ
            or code.split(".")[1:2] == [QUALITY_CATEGORY_ESTIMATED]
            for code in self.quality_codes
        )

    @property
    def average_power_kw(self) -> Decimal:
        """Average power over the interval: kWh per 15 min times 4 is kW."""
        return self.value * 4


@dataclass(frozen=True, slots=True)
class AgreedPower:
    """Agreed power (dogovorjena moč) per network-tariff time block, in kW."""

    valid_from: date
    valid_to: date
    blocks: tuple[Decimal, ...]  # index 0 is time block 1
    minimum: Decimal | None
    is_valid: bool
    entered: date | None

    def applies_to(self, day: date) -> bool:
        """True if this record is valid and covers the given day."""
        return self.is_valid and self.valid_from <= day <= self.valid_to


@dataclass(frozen=True, slots=True)
class MeteringPoint:
    """A metering point (merilna točka) identified by its GSRN."""

    gsrn: str
    kind: str | None
    supplier: str | None
    agreed_powers: tuple[AgreedPower, ...]

    def agreed_power_for(self, day: date) -> AgreedPower | None:
        """Return the agreed power that applies to the day.

        The API keeps history: superseded records stay in the list with
        is_valid=False, and next year's values appear months in advance.
        If several valid records overlap, the most recently entered one wins.
        """
        candidates = [p for p in self.agreed_powers if p.applies_to(day)]
        if not candidates:
            return None
        return max(candidates, key=lambda p: p.entered or date.min)


@dataclass(frozen=True, slots=True)
class UsagePoint:
    """A usage point (merilno mesto) identified by its EIMM, e.g. "3-123456"."""

    identifier: str
    gsrn: str | None
    name: str | None
    address: str | None
    meter_type: str | None
    connection_power_kw: Decimal | None
    phases: int | None
    has_15min_data: bool
    # GSRN and kind ("OMTO" is the billing point for consumption) of each metering point
    metering_points: tuple[tuple[str, str | None], ...]

    @property
    def consumption_metering_point(self) -> str | None:
        """GSRN of the billing metering point, which holds the agreed power."""
        for gsrn, kind in self.metering_points:
            if kind == "OMTO":
                return gsrn
        return self.metering_points[0][0] if self.metering_points else None


class MojElektroClient:
    """Small async client for the endpoints the integration needs."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        token: str,
        *,
        base_url: str = API_BASE_URL,
        request_timeout: float = 30,
    ) -> None:
        """Initialize the client. The session is owned by the caller."""
        self._session = session
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=request_timeout)

    async def validate_token(self) -> None:
        """Raise MojElektroAuthError if the token is not accepted.

        GET /reading-qualities needs only a token, so a 401 here means the
        token itself is wrong, not that it lacks access to a metering point.
        """
        await self._get("/reading-qualities")

    async def get_usage_point(self, identifier: str) -> UsagePoint:
        """Return details of a usage point (merilno mesto)."""
        data = await self._get(f"/merilno-mesto/{identifier}")
        try:
            return _parse_usage_point(data)
        except (KeyError, TypeError, ValueError, InvalidOperation) as err:
            raise MojElektroRequestError(f"Unexpected usage point data: {err}") from err

    async def get_metering_point(self, gsrn: str) -> MeteringPoint:
        """Return details of a metering point (merilna točka), incl. agreed power."""
        data = await self._get(f"/merilna-tocka/{gsrn}")
        try:
            return _parse_metering_point(data)
        except (KeyError, TypeError, ValueError, InvalidOperation) as err:
            raise MojElektroRequestError(
                f"Unexpected metering point data: {err}"
            ) from err

    async def get_readings(
        self,
        usage_point: str,
        start: date,
        end: date,
        reading_types: Iterable[ReadingType],
    ) -> dict[ReadingType, list[IntervalReading]]:
        """Return readings for the local days start..end (end exclusive).

        Long ranges are split into chunks the API accepts. Requests run one
        after another to stay well below the API rate limit (5 per second).
        """
        types = list(reading_types)
        result: dict[ReadingType, list[IntervalReading]] = {t: [] for t in types}
        chunk_start = start
        while chunk_start < end:
            chunk_end = min(chunk_start + timedelta(days=MAX_RANGE_DAYS), end)
            params = [
                ("usagePoint", usage_point),
                ("startTime", chunk_start.isoformat()),
                ("endTime", chunk_end.isoformat()),
                *(("option", f"ReadingType={t.value}") for t in types),
            ]
            data = await self._get("/meter-readings", params)
            try:
                for reading_type, readings in _parse_readings(data).items():
                    if reading_type in result:
                        result[reading_type].extend(readings)
            except (KeyError, TypeError, ValueError, InvalidOperation) as err:
                raise MojElektroRequestError(
                    f"Unexpected readings data: {err}"
                ) from err
            chunk_start = chunk_end

        for readings in result.values():
            readings.sort(key=lambda r: r.end)
        return result

    async def _get(self, path: str, params: list[tuple[str, str]] | None = None) -> Any:
        """GET a path and return decoded JSON, mapping errors to our exceptions."""
        headers = {"X-API-TOKEN": self._token, "Accept": "application/json"}
        try:
            async with self._session.get(
                f"{self._base_url}{path}",
                params=params,
                headers=headers,
                timeout=self._timeout,
            ) as response:
                if response.status == 401:
                    raise MojElektroAuthError("API token was rejected")
                if response.status == 403:
                    raise MojElektroAccessDeniedError(
                        "API token has no access to this resource"
                    )
                if response.status == 429 or response.status >= 500:
                    raise MojElektroConnectionError(
                        f"Moj elektro API returned HTTP {response.status}"
                    )
                if response.status >= 400:
                    raise MojElektroRequestError(
                        f"HTTP {response.status}: {await _error_message(response)}"
                    )
                return await response.json()
        except (TimeoutError, aiohttp.ClientError) as err:
            raise MojElektroConnectionError(
                f"Error talking to Moj elektro API: {err}"
            ) from err


async def _error_message(response: aiohttp.ClientResponse) -> str:
    """Extract the message from {"errors": [{"koda": ..., "opis": ...}]}."""
    try:
        body = await response.json(content_type=None)
        return "; ".join(f"{e['koda']}: {e['opis']}" for e in body["errors"])
    except (ValueError, KeyError, TypeError, aiohttp.ContentTypeError):
        return "no error details"


def _decimal(value: Any) -> Decimal | None:
    """Parse a decimal that the API sends as a string or number."""
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _date(value: str | None) -> date | None:
    """Parse "2026-01-01" or "2026-01-01T00:00:00Z" to a date."""
    if not value:
        return None
    return datetime.fromisoformat(value).date()


def _parse_usage_point(data: dict[str, Any]) -> UsagePoint:
    contract = data.get("pogodbeniPodatki") or {}
    technical = data.get("tehnicniPodatki") or {}
    identifier = data["identifikator"]
    return UsagePoint(
        identifier=identifier["enotniIdentifikatorMerilnegaMesta"],
        gsrn=identifier.get("gsrn"),
        name=data.get("naziv"),
        address=data.get("naslov"),
        meter_type=technical.get("tipStevca"),
        connection_power_kw=_decimal(contract.get("prikljucnaMoc")),
        phases=contract.get("steviloFaz"),
        has_15min_data=bool(contract.get("obstoj15MinutneMeritve")),
        metering_points=tuple(
            (point["gsrn"], point.get("vrsta"))
            for point in data.get("merilneTocke") or []
        ),
    )


def _parse_metering_point(data: dict[str, Any]) -> MeteringPoint:
    agreed: list[AgreedPower] = []
    for item in data.get("dogovorjeneMoci") or []:
        valid_from = _date(item.get("datumOd"))
        valid_to = _date(item.get("datumDo"))
        if valid_from is None or valid_to is None:
            continue
        blocks = tuple(
            _decimal(item.get(f"casovniBlok{i}")) or Decimal(0)
            for i in range(1, NUM_TIME_BLOCKS + 1)
        )
        agreed.append(
            AgreedPower(
                valid_from=valid_from,
                valid_to=valid_to,
                blocks=blocks,
                minimum=_decimal(item.get("minimalnaMoc")),
                is_valid=bool(item.get("veljavnost")),
                entered=_date(item.get("datumVnosa")),
            )
        )
    supplier = data.get("dobavitelj") or {}
    return MeteringPoint(
        gsrn=data["gsrn"],
        kind=data.get("vrsta"),
        supplier=supplier.get("naziv"),
        agreed_powers=tuple(agreed),
    )


def _parse_readings(data: dict[str, Any]) -> dict[ReadingType, list[IntervalReading]]:
    known = {t.value: t for t in ReadingType}
    result: dict[ReadingType, list[IntervalReading]] = {}
    for block in data.get("intervalBlocks") or []:
        reading_type = known.get(block.get("readingType"))
        if reading_type is None:
            continue
        result[reading_type] = [
            IntervalReading(
                end=datetime.fromisoformat(item["timestamp"]),
                value=Decimal(item["value"]),
                quality_codes=tuple(
                    q["readingQualityType"] for q in item.get("readingQualities") or []
                ),
            )
            for item in block.get("intervalReadings") or []
        ]
    return result
