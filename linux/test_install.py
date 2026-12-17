import json
import os
import socket
import subprocess as sp
import tempfile
import tomllib
import unittest
from ipaddress import IPv4Address
from pathlib import Path
from unittest.mock import patch

import hub
import services
import system


class InstallTest(unittest.TestCase):
    def test_discovery_and_trust_after_copy(self):
        with tempfile.TemporaryDirectory() as folder, patch("hub.run") as mise:
            home = Path(folder).resolve()
            project = home / 'dev/a "project"'
            new = home / "opt/second"
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            for repo in (project, project / "node_modules/ignored"):
                sp.run(["git", "init", "-q", repo], check=True, env=env)
            (home / "dev/link").symlink_to(project)
            code = home / ".codex/config.toml"
            code.parent.mkdir()
            code.write_text("# custom\nmodel = 'existing'\n")
            self.assertEqual(list(hub.checkouts(home)), [project])
            hub.trust(home, set(hub.checkouts(home)))
            sp.run(["git", "init", "-q", new], check=True, env=env)
            repos = set(hub.checkouts(home))
            self.assertEqual(repos, {new, project})
            hub.trust(home, repos)
            mise.assert_any_call("mise", "trust", str(new))
            claude = home / ".claude.json"
            pi = home / ".pi/agent/trust.json"
            agy = home / ".gemini/antigravity-cli/settings.json"
            files = [code, claude, pi, agy]
            stamps = [p.stat().st_mtime_ns for p in files]
            hub.trust(home, repos)
            self.assertEqual(stamps, [p.stat().st_mtime_ns for p in files])
            self.assertTrue(code.read_text().startswith("# custom\n"))
            for key in map(str, repos):
                self.assertEqual(
                    tomllib.loads(code.read_text())["projects"][key]["trust_level"],
                    "trusted",
                )
                self.assertTrue(
                    json.loads(claude.read_text())["projects"][key][
                        "hasTrustDialogAccepted"
                    ]
                )
                self.assertTrue(json.loads(pi.read_text())[key])
                self.assertEqual(
                    json.loads(agy.read_text())["trustedWorkspaces"].count(key), 1
                )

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
