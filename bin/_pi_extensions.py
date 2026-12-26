#!/usr/bin/env python3
"""Provision and retire targeted npm overrides for Pi extensions.

LinkeDOM 0.18.15 avoids the older css-what advisories but still pulls domutils
3.x through htmlparser2 10.x (GHSA-42h4-gpjh-8xhf and related advisories).
Pin htmlparser2 12.0.0 under LinkeDOM so npm resolves its domutils 4.x branch.
Retire the override once upstream requires a newer LinkeDOM or drops it;
bench-update still audits the resolved tree.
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
PARSER_VERSION = "12.0.0"
LINKEDOM_OVERRIDE = {".": OVERRIDE_VERSION, "htmlparser2": PARSER_VERSION}

_CLEAN_RANGE_RE = re.compile(
    r"^\s*(?:\^|~|>=|=)?\s*(\d+)\.(\d+)\.(\d+)(?:[-+][^\s|<>]*)?\s*$"
)


def is_clean_range(spec: object) -> bool:
    """Return True when LinkeDOM is absent or the range excludes affected releases."""
    if spec is None:
        return True
    if not isinstance(spec, str):
        return False
    match = _CLEAN_RANGE_RE.match(spec)
    if not match:
        return False
    version = tuple(int(part) for part in match.groups())
    return version > (0, 18, 15)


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


def _installed_dependency(owner: Path, name: str, root: Path) -> Path | None:
    while owner.is_relative_to(root):
        if owner.name != "node_modules":
            manifest = owner / "node_modules" / name / "package.json"
            if manifest.is_file():
                return manifest
        owner = owner.parent
    return None


def _pins_installed(npm_dir: Path, target: Path) -> bool:
    linkedom = _installed_dependency(target.parent, OVERRIDE_DEP, npm_dir)
    if linkedom is None or _read_json(linkedom).get("version") != OVERRIDE_VERSION:
        return False
    parser = _installed_dependency(linkedom.parent, "htmlparser2", npm_dir)
    return parser is not None and _read_json(parser).get("version") == PARSER_VERSION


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
        scoped[OVERRIDE_DEP] = LINKEDOM_OVERRIDE
    elif isinstance(overrides, dict):
        scoped = overrides.get(TARGET_PACKAGE)
        if isinstance(scoped, dict) and scoped.get(OVERRIDE_DEP) in (OVERRIDE_VERSION, LINKEDOM_OVERRIDE):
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
        stale_dep = needs_override and not _pins_installed(npm_dir, installed_target_path)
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
