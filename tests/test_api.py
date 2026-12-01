"""Tests for the API client: parsing, chunking and error mapping."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import aiohttp
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.mojelektro_energy.api import (
    API_BASE_URL,
    MeteringPoint,
    MojElektroAccessDeniedError,
    MojElektroAuthError,
    MojElektroClient,
    MojElektroConnectionError,
    MojElektroRequestError,
    ReadingType,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import TOKEN, USAGE_POINT_ID, load_json


@pytest.fixture
def client(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> MojElektroClient:
    """Client on HA's (mocked) aiohttp session."""
    return MojElektroClient(async_get_clientsession(hass), TOKEN)


async def test_get_usage_point(
    client: MojElektroClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """The usage point is parsed and its billing metering point is found."""
    aioclient_mock.get(
        f"{API_BASE_URL}/merilno-mesto/{USAGE_POINT_ID}",
        json=load_json("usage_point.json"),
    )
    usage_point = await client.get_usage_point(USAGE_POINT_ID)

    assert usage_point.identifier == USAGE_POINT_ID
    assert usage_point.meter_type == "AM550-TD1 PLC"
    assert usage_point.phases == 3
    assert usage_point.has_15min_data is True
    assert usage_point.consumption_metering_point == "383000000000000002"
    # The token travels in the header the API expects.
    assert aioclient_mock.mock_calls[0][3]["X-API-TOKEN"] == TOKEN


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        # Two records cover 2026; the one entered later is the valid one.
        (date(2026, 12, 1), ("2.8", "4.4", "4.5", "4.5", "4.5")),
        # Next year's record is already published.
        (date(2027, 1, 1), ("4.5", "5.0", "6.7", "6.7", "6.7")),
    ],
)
def test_agreed_power_for(
    metering_point: MeteringPoint, day: date, expected: tuple[str, ...]
) -> None:
    """Superseded and future agreed-power records are ignored."""
    agreed = metering_point.agreed_power_for(day)
    assert agreed is not None
    assert agreed.blocks == tuple(Decimal(v) for v in expected)


def test_agreed_power_for_unknown_day(metering_point: MeteringPoint) -> None:
    """No record covers the day: no value rather than a wrong one."""
    assert metering_point.agreed_power_for(date(2020, 1, 1)) is None


async def test_get_readings(
    client: MojElektroClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Readings are parsed into Decimals with interval end timestamps."""
    aioclient_mock.get(
        f"{API_BASE_URL}/meter-readings", json=load_json("meter_readings.json")
    )
    result = await client.get_readings(
        USAGE_POINT_ID, date(2026, 11, 28), date(2026, 12, 1), ReadingType
    )

    imports = result[ReadingType.ENERGY_IMPORT]
    assert len(imports) == 3 * 96
    assert imports[0].end.isoformat() == "2026-11-28T00:15:00+01:00"
    assert imports[0].start.isoformat() == "2026-11-28T00:00:00+01:00"
    assert imports[0].value == Decimal("0.1")
    assert not imports[0].is_estimated
    # The last interval was not read yet; its value is an estimate.
    assert imports[-1].is_estimated
    assert len(result[ReadingType.ENERGY_EXPORT]) == 3 * 96

    url = aioclient_mock.mock_calls[0][1]
    assert url.query["usagePoint"] == USAGE_POINT_ID
    assert url.query.getall("option") == [f"ReadingType={t.value}" for t in ReadingType]


async def test_get_readings_splits_long_ranges(
    client: MojElektroClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """The API allows at most 35 days per request, so ranges are chunked."""
    aioclient_mock.get(f"{API_BASE_URL}/meter-readings", json={"intervalBlocks": []})
    await client.get_readings(
        USAGE_POINT_ID, date(2026, 1, 1), date(2026, 3, 15), [ReadingType.ENERGY_IMPORT]
    )

    ranges = [
        (call[1].query["startTime"], call[1].query["endTime"])
        for call in aioclient_mock.mock_calls
    ]
    assert ranges == [
        ("2026-01-01", "2026-02-01"),
        ("2026-02-01", "2026-03-04"),
        ("2026-03-04", "2026-03-15"),
    ]


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, MojElektroAuthError),
        (403, MojElektroAccessDeniedError),
        (429, MojElektroConnectionError),
        (503, MojElektroConnectionError),
        (404, MojElektroRequestError),
    ],
)
async def test_http_errors(
    client: MojElektroClient,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    error: type[Exception],
) -> None:
    """HTTP statuses map to errors the integration can act on."""
    aioclient_mock.get(f"{API_BASE_URL}/reading-qualities", status=status)
    with pytest.raises(error):
        await client.validate_token()


async def test_request_error_includes_api_message(
    client: MojElektroClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """A 400 carries the API's own explanation into the exception."""
    aioclient_mock.get(
        f"{API_BASE_URL}/meter-readings", status=400, json=load_json("error_400.json")
    )
    with pytest.raises(MojElektroRequestError, match="E_4_000"):
        await client.get_readings(
            USAGE_POINT_ID, date(2026, 1, 1), date(2026, 1, 2), ReadingType
        )


@pytest.mark.parametrize("exc", [TimeoutError(), aiohttp.ClientError()])
async def test_network_errors(
    client: MojElektroClient, aioclient_mock: AiohttpClientMocker, exc: Exception
) -> None:
    """Timeouts and connection problems become MojElektroConnectionError."""
    aioclient_mock.get(f"{API_BASE_URL}/reading-qualities", exc=exc)
    with pytest.raises(MojElektroConnectionError):
        await client.validate_token()


async def test_unexpected_payload(
    client: MojElektroClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """A payload missing required fields raises instead of half-parsing."""
    aioclient_mock.get(f"{API_BASE_URL}/merilno-mesto/{USAGE_POINT_ID}", json={})
    with pytest.raises(MojElektroRequestError):
        await client.get_usage_point(USAGE_POINT_ID)
