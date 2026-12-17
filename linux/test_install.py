import os
import socket
import tempfile
import unittest
from ipaddress import IPv4Address
from pathlib import Path
from unittest.mock import patch

import services
import system


class InstallTest(unittest.TestCase):
    def test_pending_link_is_not_replaced(self):
        with patch("services.sp.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '{"status":"pending"}'
            services.connect("fixture")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(
                run.call_args.args[0], ["t3", "connect", "request", "status", "--json"]
            )

    def test_service_files(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, XDG_CACHE_HOME=""),
        ):
            home = Path(folder)
            env = home / ".t3/service.env"
            env.parent.mkdir()
            env.write_text("OTHER=keep\nNODE_DISABLE_COMPILE_CACHE=0\n")
            self.assertEqual(services.configure(home), (True, True, True))
            self.assertEqual(services.configure(home), (False, False, False))
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            self.assertIn("OTHER=keep\nNODE_DISABLE_COMPILE_CACHE=1\n", env.read_text())
            self.assertNotIn("\nPATH=", env.read_text())
            self.assertTrue((home / ".cache/claude-code-tmp").is_dir())
            path = (home / ".config/environment.d/90-bench.conf").read_text()
            self.assertIn(str(home / ".local/share/mise/shims"), path)
            self.assertIn(str(services.HERE.parent / "bin"), path)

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
