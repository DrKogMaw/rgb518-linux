#!/usr/bin/env python3
"""List compatible-looking YJX vendor HID devices without changing them."""

from mouseio import discover_devices


for device in discover_devices():
    print(f"{device.connection}: {device.serial or '(no serial)'}")
