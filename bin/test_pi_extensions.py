"""Tests for bin/_pi_extensions.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _pi_extensions as pi_ext


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class TestPiExtensions(unittest.TestCase):
    def test_clean_range_parsing(self):
        self.assertTrue(pi_ext.is_clean_range(None))
        self.assertFalse(pi_ext.is_clean_range("0.18.15"))
        self.assertFalse(pi_ext.is_clean_range("^0.18.15"))
        self.assertTrue(pi_ext.is_clean_range("0.18.16"))
        self.assertTrue(pi_ext.is_clean_range(">=0.19.0"))
        self.assertTrue(pi_ext.is_clean_range("^1.0.0"))
        self.assertFalse(pi_ext.is_clean_range("^0.16.0"))
        self.assertFalse(pi_ext.is_clean_range("0.18.14"))
        self.assertFalse(pi_ext.is_clean_range("*"))
        self.assertFalse(pi_ext.is_clean_range("^0.16.0 || ^0.18.15"))

    def test_noop_without_pi_web_access(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            write_json(home / ".pi/agent/settings.json", {"packages": ["npm:pi-multi-pass"]})
            self.assertEqual(pi_ext.reconcile(home, sync=True), (False, False))
            self.assertFalse((home / ".pi/agent/npm/package.json").exists())

    def test_fresh_seed_creates_override_without_npm(self):
        with tempfile.TemporaryDirectory() as folder, patch("subprocess.run") as run:
            home = Path(folder)
            write_json(home / ".pi/agent/settings.json", {"packages": ["npm:pi-web-access"]})
            self.assertEqual(pi_ext.reconcile(home, sync=False), (True, False))
            self.assertEqual(pi_ext.reconcile(home, sync=False), (False, False))
            run.assert_not_called()
            manifest = json.loads((home / ".pi/agent/npm/package.json").read_text())
            self.assertEqual(
                manifest,
                {
                    "name": "pi-extensions",
                    "private": True,
                    "overrides": {
                        "pi-web-access": {"linkedom": {".": "0.18.15", "htmlparser2": "12.0.0"}}
                    },
                },
            )

    def test_preserves_dependencies_and_unrelated_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            write_json(
                home / ".pi/agent/npm/package.json",
                {
                    "name": "pi-extensions",
                    "private": True,
                    "dependencies": {
                        "pi-multi-pass": "^1.17.0",
                        "pi-web-access": "^0.49.0",
                    },
                    "overrides": {"other-pkg": {"foo": "1.2.3"}},
                },
            )
            self.assertEqual(pi_ext.reconcile(home, sync=False), (True, False))
            manifest = json.loads((home / ".pi/agent/npm/package.json").read_text())
            self.assertEqual(
                manifest["dependencies"],
                {"pi-multi-pass": "^1.17.0", "pi-web-access": "^0.49.0"},
            )
            self.assertEqual(
                manifest["overrides"],
                {
                    "other-pkg": {"foo": "1.2.3"},
                    "pi-web-access": {"linkedom": {".": "0.18.15", "htmlparser2": "12.0.0"}},
                },
            )

    def test_sync_reinstalls_when_installed_linkedom_is_old_and_skips_when_clean(self):
        with tempfile.TemporaryDirectory() as folder, patch("subprocess.run") as run:
            home = Path(folder)
            npm_dir = home / ".pi/agent/npm"
            write_json(
                npm_dir / "package.json",
                {
                    "name": "pi-extensions",
                    "private": True,
                    "dependencies": {"pi-web-access": "^0.49.0"},
                },
            )
            write_json(
                npm_dir / "node_modules/pi-web-access/package.json",
                {"name": "pi-web-access", "version": "0.49.0", "dependencies": {"linkedom": "^0.16.0"}},
            )
            write_json(
                npm_dir / "node_modules/linkedom/package.json",
                {"name": "linkedom", "version": "0.16.12"},
            )
            self.assertEqual(pi_ext.reconcile(home, sync=True), (True, True))
            run.assert_called_once_with(
                [
                    "npm",
                    "--prefix",
                    str(npm_dir.resolve()),
                    "install",
                    "--legacy-peer-deps",
                    "--no-audit",
                    "--no-fund",
                ],
                check=True,
            )

            run.reset_mock()
            write_json(
                npm_dir / "node_modules/linkedom/package.json",
                {"name": "linkedom", "version": "0.18.15"},
            )
            write_json(
                npm_dir / "node_modules/linkedom/node_modules/htmlparser2/package.json",
                {"name": "htmlparser2", "version": "10.1.0"},
            )
            self.assertEqual(pi_ext.reconcile(home, sync=True), (False, True))
            run.assert_called_once()
            run.reset_mock()
            write_json(
                npm_dir / "node_modules/linkedom/node_modules/htmlparser2/package.json",
                {"name": "htmlparser2", "version": "12.0.0"},
            )
            self.assertEqual(pi_ext.reconcile(home, sync=True), (False, False))
            run.assert_not_called()

    def test_sync_retires_override_once_upstream_upgrades_or_drops_linkedom(self):
        for deps in ({"linkedom": "^0.18.16"}, {}):
            with self.subTest(deps=deps), tempfile.TemporaryDirectory() as folder, patch(
                "subprocess.run"
            ) as run:
                home = Path(folder)
                npm_dir = home / ".pi/agent/npm"
                write_json(
                    npm_dir / "package.json",
                    {
                        "name": "pi-extensions",
                        "private": True,
                        "dependencies": {"pi-web-access": "^0.50.0"},
                        "overrides": {
                            "pi-web-access": {"linkedom": {".": "0.18.15", "htmlparser2": "12.0.0"}},
                            "other-pkg": {"foo": "1.0.0"},
                        },
                    },
                )
                write_json(
                    npm_dir / "node_modules/pi-web-access/package.json",
                    {"name": "pi-web-access", "version": "0.50.0", "dependencies": deps},
                )
                self.assertEqual(pi_ext.reconcile(home, sync=True), (True, True))
                manifest = json.loads((npm_dir / "package.json").read_text())
                self.assertEqual(manifest["overrides"], {"other-pkg": {"foo": "1.0.0"}})
                run.assert_called_once()

    def test_retire_removes_empty_overrides_and_keeps_custom_pin(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            npm_dir = home / ".pi/agent/npm"
            write_json(
                npm_dir / "package.json",
                {
                    "name": "pi-extensions",
                    "private": True,
                    "dependencies": {"pi-web-access": "^0.50.0"},
                    "overrides": {"pi-web-access": {"linkedom": "0.18.15"}},
                },
            )
            write_json(
                npm_dir / "node_modules/pi-web-access/package.json",
                {"name": "pi-web-access", "version": "0.50.0", "dependencies": {"linkedom": "^0.19.0"}},
            )
            self.assertEqual(pi_ext.reconcile(home, sync=False), (True, False))
            manifest = json.loads((npm_dir / "package.json").read_text())
            self.assertNotIn("overrides", manifest)

            write_json(
                npm_dir / "package.json",
                {
                    "name": "pi-extensions",
                    "private": True,
                    "dependencies": {"pi-web-access": "^0.50.0"},
                    "overrides": {"pi-web-access": {"linkedom": "0.19.9"}},
                },
            )
            self.assertEqual(pi_ext.reconcile(home, sync=False), (False, False))
            manifest = json.loads((npm_dir / "package.json").read_text())
            self.assertEqual(manifest["overrides"]["pi-web-access"]["linkedom"], "0.19.9")


if __name__ == "__main__":
    unittest.main()
