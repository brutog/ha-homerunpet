"""Constants of the homerunPET (霍曼宠物) cloud, taken from the Android apps.

There are two builds of the app: the Chinese one (3.6.7) and the international one
(com.homerun.petsmartinter3, 3.6.13). Each has its own app id and signing secret.
These are app constants shipped in every copy of the APK, not user secrets.
"""

from __future__ import annotations

from dataclasses import dataclass

# Legacy API: POST /app/v1/..., body {data, timestamp, sign}, header x-token.
BASE_URL_CN = "https://api.homerunsmart.com"
BASE_URLS = {
    "cn": BASE_URL_CN,
    "eu": "https://euapi.homerunsmart.com",
    "us": "https://usapi.homerunsmart.com",
    "sgp": "https://sgpapi.homerunsmart.com",
    "ind": "https://indapi.homerunsmart.com",
    "sa": "https://saapi.homerunsmart.com",
}

# Newer app API (HMAC-signed REST). Only used here for the country list that the
# app's login screen shows: it says which host and which login fields a country uses.
APP_API_URL = "https://app.homerunsmartapi.com"
COUNTRIES_PATH = "/v1/common/countries"


@dataclass(frozen=True)
class AppBuild:
    """Per-build constants of the app."""

    name: str
    sign_secret: str  # Contacts.APP_SECRET: "appKey" in the legacy sign, HMAC key of the new API
    app_id: str  # Contacts.appId, sent on login
    application_id: str  # Contacts.X_Application_Id, X-Application-Id header
    version: str


BUILD_CN = AppBuild(
    name="cn",
    sign_secret="8946644a4eb35e50f83f96dbb6403dab",
    app_id="ddf3f28b7bda47bf83aafba9faf611bc",
    application_id="f73b2c3ca9031565e6d6b9337d762bd9",
    version="3.6.7",
)
BUILD_INTL = AppBuild(
    name="intl",
    sign_secret="89d41a45fd652ff205b550ca8dfd07e1",
    app_id="53322784fb6c43a19a4f50662ecb852f",
    application_id="a7a84fc90707952b42d7434b9ab78007",
    version="3.6.13",
)


def build_for_region(region: str | None) -> AppBuild:
    """Accounts of the Chinese cloud use the Chinese app, every other cloud the international one."""
    return BUILD_CN if (region or "cn") == "cn" else BUILD_INTL


# MD5Pwd(): MD5(PWD_KEY + password + PWD_SALT)[7:27]. Same in both builds.
PWD_KEY = "akbumgokcupum36vh0okfp7hkfz4m2m5"
PWD_SALT = "#q&8UT6eRV79ol4*"

APP_SECRET = BUILD_CN.sign_secret  # default of signing.sign()

CODE_OK = "200"
CODE_AUTH_INVALID = "4001"  # the app treats it as "session invalid / kicked" and logs out

# EZVIZ otap proxy (CS106 and other EZVIZ-module boxes).
OTAP_PROP = "/api/v3/device/otap/prop"
OTAP_ACTION = "/api/v3/device/otap/action"
CATEGORY_GLOBAL = "global"
DOMAIN_CUSTOM = "customDomain"

CATEG_LITTER_BOX = "CatLitterBox"

CLEAN_DELAY_RANGE = (1, 60)  # minutes, as the app's picker allows
