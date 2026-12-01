"""Constants for the Moj elektro Energy integration."""

from datetime import timedelta
import logging

DOMAIN = "mojelektro_energy"
LOGGER = logging.getLogger(__package__)

# Config entry data key for the usage point ID (EIMM), e.g. "3-123456".
# The API token is stored under homeassistant.const.CONF_API_TOKEN.
CONF_USAGE_POINT = "usage_point"

# Moj elektro is a Slovenian service: calendar days follow Slovenian time,
# whatever time zone the Home Assistant instance uses.
API_TIME_ZONE = "Europe/Ljubljana"

# New data shows up once a day, usually between 06:00 and 11:00. Polling
# hourly picks it up soon after it appears and costs one request per hour.
UPDATE_INTERVAL = timedelta(hours=1)

# Usage point and agreed power change rarely; refresh them a few times a day.
STATIC_DATA_MAX_AGE = timedelta(hours=12)

# Estimated readings are replaced by measured ones later, so every update
# re-reads the last few days and overwrites the hourly statistics.
REFETCH_DAYS = 7

# How much history to import into long-term statistics on first setup.
INITIAL_BACKFILL_DAYS = 365
