"""Small, dependency-free reader for YJX HID interface 2 on Linux.

Only published read commands are used on unidentified mice. The optional
lighting write is confined to a model-specific profile.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import select
import time

from device_profile import target_devices


SYS_HIDRAW = Path("/sys/class/hidraw")
REPORT_SIZE = 64
YJX_IDS = {(0xA8A4, 0x2255), (0xA8A5, 0x2255)}
VENDOR_DESCRIPTOR_PREFIX = bytes.fromhex("06 01 ff 09 10 a1 01")


class MouseError(RuntimeError):
    pass


class AccessDenied(MouseError):
    pass


class NoResponse(MouseError):
    pass


@dataclass(frozen=True)
class Device:
    path: Path
    vendor_id: int
    product_id: int
    connection: str
    serial: str


@dataclass(frozen=True)
class Status:
    device: Device
    battery_percent: int | None
    charging: bool | None
    light_mode: int | None
    firmware: str | None


KEY_CHOICES = {
    **{f"F{i}": 0x3A + i - 1 for i in range(1, 13)},
    **{f"F{i}": 0x68 + i - 13 for i in range(13, 25)},
    **{chr(ord("A") + i): 0x04 + i for i in range(26)},
    **{str(i): 0x1E + i - 1 for i in range(1, 10)},
    "0": 0x27,
    "Space": 0x2C,
    "Tab": 0x2B,
    "Enter": 0x28,
    "Escape": 0x29,
    "[": 0x2F,
    "]": 0x30,
    "-": 0x2D,
    "=": 0x2E,
}


def key_action(name: str) -> tuple[int, int, int, int]:
    if name == "Factory":
        return (0xFF, 0xFF, 0xFF, 0xFF)
    if name == "Disabled":
        return (0x20, 0, 0, 0)
    if name == "Mouse 4":
        return (0x20, 8, 0, 0)
    if name == "Mouse 5":
        return (0x20, 16, 0, 0)
    if name not in KEY_CHOICES:
        raise ValueError(f"Unsupported key: {name}")
    return (0x10, 0, KEY_CHOICES[name], 0)


def action_name(entry: tuple[int, int, int, int]) -> str:
    for name in ("Factory", "Disabled", "Mouse 4", "Mouse 5", *KEY_CHOICES):
        if key_action(name) == entry:
            return name
    return "Other device mapping"


def _read_device(node: Path) -> Device | None:
    sysdev = node / "device"
    try:
        properties = dict(
            line.split("=", 1)
            for line in (sysdev / "uevent").read_text().splitlines()
            if "=" in line
        )
        _, vendor, product = properties["HID_ID"].split(":")
        vid, pid = int(vendor, 16), int(product, 16)
        descriptor = (sysdev / "report_descriptor").read_bytes()
        # Interface 2 alone is the vendor configuration channel. Its descriptor
        # is unnumbered, 64-byte input/output. Never open the keyboard channel.
        if (vid, pid) not in YJX_IDS or ":1.2/" not in str(sysdev.resolve()):
            return None
        if not descriptor.startswith(VENDOR_DESCRIPTOR_PREFIX):
            return None
        if b"\x85" in descriptor or b"\x95\x40" not in descriptor:
            return None
        return Device(
            path=Path("/dev") / node.name,
            vendor_id=vid,
            product_id=pid,
            connection="USB cable" if vid == 0xA8A4 else "2.4 GHz receiver",
            serial=properties.get("HID_UNIQ", ""),
        )
    except (OSError, ValueError, KeyError):
        return None


def discover_devices() -> list[Device]:
    devices = [d for node in sorted(SYS_HIDRAW.glob("hidraw*")) if (d := _read_device(node))]
    return sorted(devices, key=lambda d: (d.vendor_id != 0xA8A4, str(d.path)))


def frame(command: int, kind: int = 0, payload: bytes = b"") -> bytes:
    if not 0 <= command <= 255 or len(payload) > 60:
        raise ValueError("invalid HID command")
    report = bytearray(REPORT_SIZE)
    report[0:3] = bytes((0x55, command, kind))
    report[4 : 4 + len(payload)] = payload
    report[3] = sum(report[4:]) & 0xFF
    return bytes(report)


def documented_frame(hex_bytes: str) -> bytes:
    """Pad a published request exactly; YJX variants differ at byte 3."""
    data = bytes.fromhex(hex_bytes)
    return data.ljust(REPORT_SIZE, b"\0")


def transact(device: Device, request: bytes, timeout: float = 1.2) -> bytes:
    if len(request) != REPORT_SIZE or request[0] != 0x55:
        raise ValueError("request must be a 64-byte YJX frame")
    try:
        fd = os.open(device.path, os.O_RDWR | os.O_NONBLOCK)
    except PermissionError as exc:
        raise AccessDenied(f"Access denied to {device.path}") from exc
    except OSError as exc:
        raise MouseError(f"Cannot open {device.path}: {exc.strerror}") from exc
    try:
        # Discard unsolicited DPI notifications before sending one request.
        for _ in range(32):
            try:
                if not os.read(fd, REPORT_SIZE):
                    break
            except BlockingIOError:
                break
        if os.write(fd, request) != REPORT_SIZE:
            raise MouseError("Incomplete HID write")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            readable, _, _ = select.select([fd], [], [], max(0, deadline - time.monotonic()))
            if not readable:
                break
            try:
                reply = os.read(fd, REPORT_SIZE)
            except BlockingIOError:
                continue
            if len(reply) == REPORT_SIZE and reply[:2] == bytes((0xAA, request[1])):
                return reply
        raise NoResponse(f"No response from the {device.connection.lower()}")
    except OSError as exc:
        raise MouseError(f"HID communication failed: {exc.strerror}") from exc
    finally:
        os.close(fd)


def read_status(device: Device) -> Status:
    try:
        battery_reply = transact(device, documented_frame("55 30 a5 0b 2e 01 01 00 00 00"))
    except NoResponse:
        battery_reply = transact(device, frame(0x30, 0xA5, bytes((0x2E, 1, 1, 0, 0, 0))))
    percent = battery_reply[8]
    if not 0 <= percent <= 100 or battery_reply[9] not in (0, 1):
        raise MouseError("Mouse returned an invalid battery reading")
    charging = bool(battery_reply[9])
    try:
        try:
            config_reply = transact(device, documented_frame("55 0e"))
        except NoResponse:
            config_reply = transact(device, frame(0x0E, 0xA5, bytes((0x2F, 1, 1, 0, 0))))
        light_mode = config_reply[9] if any(config_reply[8:55]) else None
    except NoResponse:
        light_mode = None
    try:
        version_reply = transact(device, frame(0x03))
        firmware = version_reply[8:40].split(b"\0", 1)[0].decode("ascii", "replace").strip() or None
    except NoResponse:
        firmware = None
    return Status(device, percent, charging, light_mode, firmware)


def set_518_light_mode(device: Device, mode: int) -> Status:
    """Set a verified light mode on the owner's model 518 or its receiver."""
    if (device.vendor_id, device.serial) not in target_devices():
        raise MouseError("Configure this mouse in mouse-profile.json before changing its light")
    if mode not in (0, 1, 2):
        raise ValueError("light mode must be off, steady, or breathing")
    before = read_status(device)
    if before.light_mode not in (0, 1, 2):
        raise MouseError("This mouse's lighting mode does not match the known 0–2 command")
    transact(device, frame(0x21, 0, bytes((3, 0, 0, 0, 0, 0, mode))))
    time.sleep(0.12)
    status = read_status(device)
    if status.light_mode != mode:
        raise MouseError("The mouse did not confirm the lighting change")
    return status


def read_buttons(device: Device) -> tuple[tuple[int, int, int, int], ...]:
    """Read the eight-entry button table without changing it."""
    reply = transact(device, frame(0x08, 0xA5, bytes((0x20,))))
    if reply[4] != 0x20:
        raise MouseError("Unexpected button table format")
    return tuple(tuple(reply[8 + 4*i:12 + 4*i]) for i in range(8))


def _write_button_table(device: Device, table: tuple[tuple[int, int, int, int], ...]) -> None:
    if len(table) != 8 or any(len(entry) != 4 for entry in table):
        raise ValueError("Need eight button entries")
    payload = bytes((0x20, 0, 0, 0)) + b"".join(bytes(entry) for entry in table)
    transact(device, frame(0x09, 0xA5, payload))


def set_518_side_buttons(
    device: Device, back_action: str, forward_action: str
) -> tuple[tuple[int, int, int, int], ...]:
    """Save only the side-button entries through this mouse or its receiver."""
    if (device.vendor_id, device.serial) not in target_devices():
        raise MouseError("Configure this mouse in mouse-profile.json before changing its buttons")
    before = read_buttons(device)
    # Slot 3 is physical Back, and slot 4 is physical Front on this RGB518.
    back = before[3] if back_action == "Keep current" else key_action(back_action)
    forward = before[4] if forward_action == "Keep current" else key_action(forward_action)
    after = list(before)
    after[3], after[4] = back, forward
    target = tuple(after)
    if target == before:
        return before
    _write_button_table(device, target)
    readback = read_buttons(device)
    if readback != target:
        # Restore the exact table that was read before the attempted change.
        try:
            _write_button_table(device, before)
        except MouseError:
            pass
        raise MouseError("The mouse did not confirm both button mappings")
    return readback
