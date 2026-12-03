import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from device_profile import target_devices


class DeviceProfileTests(unittest.TestCase):
    def test_missing_profile_allows_no_writes(self):
        with TemporaryDirectory() as directory, patch(
            "device_profile.PROFILE_FILE", Path(directory) / "missing.json"
        ):
            self.assertEqual(target_devices(), set())

    def test_only_serials_in_local_profile_are_selected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "mouse-profile.json"
            path.write_text(json.dumps({
                "usb_serial": "TEST_USB", "receiver_serial": "TEST_RECEIVER"
            }), encoding="utf-8")
            with patch("device_profile.PROFILE_FILE", path):
                self.assertEqual(target_devices(), {
                    (0xA8A4, "TEST_USB"), (0xA8A5, "TEST_RECEIVER")
                })
