import socket
import unittest
from ipaddress import IPv4Address

import system


class InstallTest(unittest.TestCase):
    def test_system(self):
        before = "etc/ufw/before.rules"
        pac = "etc/pacman.conf"
        base = {before: "*filter\nCOMMIT\n", pac: "[options]\n#CheckSpace\n"}
        settings = {"router": str(IPv4Address(socket.INADDR_LOOPBACK))}
        files = system.files(settings, "fixture", base.__getitem__)
        self.assertEqual(files[pac], "[options]\nCheckSpace\n")
        self.assertIn("-p igmp", files[before])
        self.assertNotIn("etc/systemd/zram-generator.conf", files)
        self.assertFalse(any("sleep" in key or "wifi" in key for key in files))
        self.assertEqual(files, system.files(settings, "fixture", files.__getitem__))
        with self.assertRaises(ValueError):
            system.files({"router": "bad"}, "fixture", base.__getitem__)


if __name__ == "__main__":
    unittest.main()
