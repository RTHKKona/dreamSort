# in-app self updater

from .download import UpdateVerificationError, download_asset, verify_file
from .feed import UpdateInfo, fetch_update
from .helper import apply_update
from .settings import load_settings, save_settings
from .swap import can_apply, stage_and_relaunch, sweep_leftovers
from .transfer import TransferError

__all__ = [
    "TransferError",
    "UpdateInfo",
    "UpdateVerificationError",
    "apply_update",
    "can_apply",
    "download_asset",
    "fetch_update",
    "load_settings",
    "save_settings",
    "stage_and_relaunch",
    "sweep_leftovers",
    "verify_file",
]
