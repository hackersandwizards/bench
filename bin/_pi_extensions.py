#!/usr/bin/env python3
"""Provision and retire targeted npm overrides for Pi extensions.

Workaround: pi-web-access@0.49.0 declares linkedom ^0.16.0, which pulls css-what
versions affected by three moderate advisories (four npm audit findings) with no
non-breaking `npm audit fix` path. Overriding linkedom to 0.18.15 for
pi-web-access resolves to css-select@7.0.0 and css-what@8.1.0 (0 advisories).

Removal point: delete this override once upstream pi-web-access depends on
linkedom >= 0.18.15 or drops linkedom. reconcile() retires the override
automatically as soon as the installed pi-web-access manifest meets that rule.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TARGET_PACKAGE = "pi-web-access"
OVERRIDE_DEP = "linkedom"
OVERRIDE_VERSION = "0.18.15"
MIN_CLEAN_VERSION = (0, 18, 15)

_CLEAN_RANGE_RE = re.compile(
    r"^\s*(?:\^|~|>=|=)?\s*(\d+)\.(\d+)\.(\d+)(?:[-+][^\s|<>]*)?\s*$"
)
_EXACT_VERSION_RE = re.compile(r"^\s*(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def _parse_version(text: object) -> tuple[int, int, int] | None:
    if not isinstance(text, str):
        return None
    match = _EXACT_VERSION_RE.match(text)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def is_clean_range(spec: object) -> bool:
    """Return True when a dependency spec guarantees linkedom >= MIN_CLEAN_VERSION."""
    if spec is None:
        return True
    if not isinstance(spec, str):
        return False
    match = _CLEAN_RANGE_RE.match(spec)
    if not match:
        return False
    version = tuple(int(part) for part in match.groups())
    return version >= MIN_CLEAN_VERSION


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"Expected JSON object in {path}")
    return data


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(data, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _pi_settings_requests_target(home: Path) -> bool:
    settings = _read_json(home / ".pi/agent/settings.json")
    packages = settings.get("packages")
    if not isinstance(packages, list):
        return False
    prefix = f"npm:{TARGET_PACKAGE}"
    for entry in packages:
        if isinstance(entry, str) and (entry == prefix or entry.startswith(f"{prefix}@")):
            return True
    return False


def _manifest_mentions_target(manifest: dict) -> bool:
    deps = manifest.get("dependencies")
    if isinstance(deps, dict) and TARGET_PACKAGE in deps:
        return True
    overrides = manifest.get("overrides")
    return isinstance(overrides, dict) and TARGET_PACKAGE in overrides


def _installed_linkedom_version(npm_dir: Path) -> tuple[int, int, int] | None:
    for rel in (
        Path("node_modules") / TARGET_PACKAGE / "node_modules" / OVERRIDE_DEP / "package.json",
        Path("node_modules") / OVERRIDE_DEP / "package.json",
    ):
        pkg = _read_json(npm_dir / rel)
        version = _parse_version(pkg.get("version"))
        if version is not None:
            return version
    return None


def reconcile(home: Path, *, sync: bool = False) -> tuple[bool, bool]:
    """Reconcile ~/.pi/agent/npm/package.json and optionally sync via npm.

    Returns (manifest_changed, npm_synced).
    """
    npm_dir = home / ".pi/agent/npm"
    manifest_path = npm_dir / "package.json"
    manifest = _read_json(manifest_path)

    configured = _pi_settings_requests_target(home)
    mentioned = _manifest_mentions_target(manifest)
    if not configured and not mentioned:
        return False, False

    installed_target_path = npm_dir / "node_modules" / TARGET_PACKAGE / "package.json"
    target_installed = installed_target_path.is_file()
    if target_installed:
        target_pkg = _read_json(installed_target_path)
        deps = target_pkg.get("dependencies")
        dep_spec = deps.get(OVERRIDE_DEP) if isinstance(deps, dict) else None
        needs_override = not is_clean_range(dep_spec)
    else:
        needs_override = configured or (
            isinstance(manifest.get("dependencies"), dict)
            and TARGET_PACKAGE in manifest["dependencies"]
        )

    updated = json.loads(json.dumps(manifest))
    if not updated:
        updated = {"name": "pi-extensions", "private": True}

    overrides = updated.get("overrides")
    if needs_override:
        if not isinstance(overrides, dict):
            overrides = {}
            updated["overrides"] = overrides
        scoped = overrides.get(TARGET_PACKAGE)
        if not isinstance(scoped, dict):
            scoped = {}
            overrides[TARGET_PACKAGE] = scoped
        scoped[OVERRIDE_DEP] = OVERRIDE_VERSION
    elif isinstance(overrides, dict):
        scoped = overrides.get(TARGET_PACKAGE)
        if isinstance(scoped, dict) and scoped.get(OVERRIDE_DEP) == OVERRIDE_VERSION:
            del scoped[OVERRIDE_DEP]
            if not scoped:
                del overrides[TARGET_PACKAGE]
            if not overrides:
                del updated["overrides"]

    changed = updated != manifest or not manifest_path.exists()
    if changed and (updated or manifest_path.exists()):
        _write_json_atomic(manifest_path, updated)

    synced = False
    if sync and target_installed:
        installed_dep = _installed_linkedom_version(npm_dir)
        stale_dep = needs_override and (
            installed_dep is None or installed_dep < MIN_CLEAN_VERSION
        )
        if changed or stale_dep:
            real_root = str(npm_dir.resolve())
            subprocess.run(
                [
                    "npm",
                    "--prefix",
                    real_root,
                    "install",
                    "--legacy-peer-deps",
                    "--no-audit",
                    "--no-fund",
                ],
                check=True,
            )
            synced = True

    return changed, synced


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--seed",
        action="store_true",
        help="Ensure the targeted override is present in ~/.pi/agent/npm/package.json without running npm.",
    )
    mode.add_argument(
        "--sync",
        action="store_true",
        help="Reconcile the override against installed pi-web-access and run npm install when needed.",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home(),
        help="Override home directory (for testing).",
    )
    args = parser.parse_args(argv)
    reconcile(args.home, sync=args.sync)
    return 0


if __name__ == "__main__":
    sys.exit(main())
