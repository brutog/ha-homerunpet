"""homerunPET (霍曼宠物) cloud client, independent of Home Assistant."""

from .client import HomerunClient
from .exceptions import HomerunApiError, HomerunAuthError, HomerunConnectionError, HomerunError
from .models import (
    AutoClean,
    Country,
    Device,
    LitterBoxState,
    LitterMargin,
    LoginAccount,
    MachineTask,
    NightMode,
    ToiletVisit,
)

__all__ = [
    "AutoClean",
    "Country",
    "Device",
    "LoginAccount",
    "HomerunApiError",
    "HomerunAuthError",
    "HomerunClient",
    "HomerunConnectionError",
    "HomerunError",
    "LitterBoxState",
    "LitterMargin",
    "MachineTask",
    "NightMode",
    "ToiletVisit",
]
