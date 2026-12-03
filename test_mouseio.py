import unittest
from pathlib import Path
from unittest.mock import patch

from mouseio import (Device, MouseError, Status, action_name, documented_frame, frame,
                     key_action, read_status, set_518_light_mode, set_518_side_buttons)


DEVICE = Device(Path("/dev/hidraw8"), 0xA8A4, 0x2255, "USB cable", "TEST_USB_SERIAL")
RECEIVER = Device(Path("/dev/hidraw4"), 0xA8A5, 0x2255,
                  "2.4 GHz receiver", "TEST_RECEIVER_SERIAL")


def reply(command, **fields):
    data = bytearray(64)
    data[:2] = bytes((0xAA, command))
    for index, value in fields.items():
        data[int(index)] = value
    return bytes(data)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        targets = {(DEVICE.vendor_id, DEVICE.serial), (RECEIVER.vendor_id, RECEIVER.serial)}
        config = patch("mouseio.target_devices", return_value=targets)
        config.start()
        self.addCleanup(config.stop)

    def test_published_battery_request_and_light_request(self):
        self.assertEqual(
            documented_frame("55 30 a5 0b 2e 01 01 00 00 00")[:10],
            bytes.fromhex("55 30 a5 0b 2e 01 01 00 00 00"),
        )
        self.assertEqual(
            frame(0x21, 0, bytes((3, 0, 0, 0, 0, 0, 1)))[:11],
            bytes.fromhex("55 21 00 04 03 00 00 00 00 00 01"),
        )

    def test_reads_real_percentage_and_charging_flag(self):
        battery = reply(0x30, **{"8": 19, "9": 1})
        config = reply(0x0E, **{"9": 2})
        version = reply(0x03)
        with patch("mouseio.transact", side_effect=[battery, config, version]) as io:
            status = read_status(DEVICE)
        self.assertEqual((status.battery_percent, status.charging, status.light_mode), (19, True, 2))
        self.assertEqual(io.call_count, 3)

    def test_rejects_out_of_range_battery(self):
        with patch("mouseio.transact", return_value=reply(0x30, **{"8": 255, "9": 0})):
            with self.assertRaises(MouseError):
                read_status(DEVICE)

    def test_no_light_write_when_mode_does_not_match(self):
        bad = Status(DEVICE, 55, False, 6, None)
        with patch("mouseio.read_status", return_value=bad), patch("mouseio.transact") as io:
            with self.assertRaises(MouseError):
                set_518_light_mode(DEVICE, 0)
        io.assert_not_called()

    def test_no_light_write_to_different_receiver(self):
        receiver = Device(Path("/dev/hidraw4"), 0xA8A5, 0x2255,
                          "2.4 GHz receiver", "different receiver")
        with patch("mouseio.transact") as io:
            with self.assertRaises(MouseError):
                set_518_light_mode(receiver, 0)
        io.assert_not_called()

    def test_receiver_breathing_write_requires_readback(self):
        before = Status(RECEIVER, 55, False, 1, None)
        after = Status(RECEIVER, 55, False, 2, None)
        with patch("mouseio.read_status", side_effect=[before, after]), \
             patch("mouseio.transact", return_value=reply(0x21)) as io, \
             patch("mouseio.time.sleep"):
            result = set_518_light_mode(RECEIVER, 2)
        self.assertEqual(result.light_mode, 2)
        self.assertEqual(io.call_args.args[1][1], 0x21)
        self.assertEqual(io.call_args.args[1][10], 2)

    def test_two_side_keys_keep_every_other_button(self):
        original = tuple((0xFF, 0xFF, 0xFF, 0xFF) for _ in range(8))
        changed = list(original)
        changed[3], changed[4] = key_action("F9"), key_action("F10")
        with patch("mouseio.read_buttons", side_effect=[original, tuple(changed)]), \
             patch("mouseio._write_button_table") as write:
            result = set_518_side_buttons(DEVICE, "F9", "F10")
        self.assertEqual(result, tuple(changed))
        self.assertEqual(write.call_args.args[1][0:3], original[0:3])
        self.assertEqual(write.call_args.args[1][5:], original[5:])
        self.assertEqual(action_name(result[3]), "F9")   # physical back
        self.assertEqual(action_name(result[4]), "F10")  # physical front

    def test_button_write_rejects_other_receiver(self):
        receiver = Device(Path("/dev/hidraw4"), 0xA8A5, 0x2255,
                          "2.4 GHz receiver", "different receiver")
        with patch("mouseio.read_buttons") as read:
            with self.assertRaises(MouseError):
                set_518_side_buttons(receiver, "F9", "F10")
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
