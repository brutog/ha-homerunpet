"""Constants of the homerunPET integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "homerun"
MANUFACTURER = "homerunPET"

CONF_TOKEN = "token"
CONF_REGION = "region"
CONF_BASE_URL = "base_url"
CONF_CLIENT_DEVICE_ID = "client_device_id"
# Stored login for automatic re-login: kind, account, password_hash, country_code,
# region, area_code. password_hash is the app's MD5Pwd(); the password itself is not kept.
CONF_LOGIN = "login"

# Config flow fields
CONF_COUNTRY = "country"
CONF_ACCOUNT_KIND = "account_kind"
CONF_ACCOUNT = "account"
CONF_PASSWORD = "password"

DEFAULT_REGION = "cn"

# Each refresh is ~7 requests per box: status, MachineTask, LitterMargin, visits,
# cleanings, faults. Settings (6 more props + firmware) are read every SETTINGS_EVERY.
SCAN_INTERVAL = timedelta(seconds=60)
SETTINGS_EVERY = timedelta(minutes=10)

CLEAN_DELAY_MIN = 1
CLEAN_DELAY_MAX = 60

EVENT_CAT_VISIT = "cat_visit"
