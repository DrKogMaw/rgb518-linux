"""Local, untracked selection of the mouse and receiver to control."""

import json
from pathlib import Path


PROFILE_FILE = Path(__file__).with_name("mouse-profile.json")


def target_devices() -> set[tuple[int, str]]:
    try:
        profile = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
        usb_serial = profile["usb_serial"].strip()
        receiver_serial = profile["receiver_serial"].strip()
    except (OSError, ValueError, KeyError, AttributeError):
        return set()
    devices = set()
    if usb_serial:
        devices.add((0xA8A4, usb_serial))
    if receiver_serial:
        devices.add((0xA8A5, receiver_serial))
    return devices
