"""Prune shared Chrome for Testing downloads without running package code."""

import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

DAY = 86400
VERSION = r"[0-9]+(?:\.[0-9]+){3}"
PLATFORM = r"linux(?:_arm)?|mac(?:_arm)?|win(?:32|64)"
BUILD = re.compile(rf"({PLATFORM})-({VERSION})")
KINDS = ("chrome", "chrome-headless-shell")
REVISION_FILES = [
    Path(lib, "puppeteer", "revisions.js") for lib in ("lib", "lib/esm", "lib/cjs")
] + [Path("internal/revisions.js"), Path("revisions.js"), Path("src/revisions.ts")]


def require_walk(error):
    raise error


def puppeteer_pins(home):
    pins = {kind: set() for kind in KINDS}
    for root in (home / "dev", home / "opt", home / "node_modules", home / ".bun/install/global/node_modules"):
        if not root.exists():
            continue
        for folder, dirs, _ in os.walk(root, onerror=require_walk):
            dirs[:] = [name for name in dirs if name != ".git" and Path(folder, name) != home / "dev/_archive"]
            if "puppeteer-core" not in dirs or "node_modules" not in Path(folder).parts:
                continue
            dirs.remove("puppeteer-core")
            package = Path(folder, "puppeteer-core")
            files = [package / relative for relative in REVISION_FILES if (package / relative).is_file()]
            if not files:
                raise ValueError(f"cannot locate revisions in {package}")
            for file in files:
                text = file.read_text(encoding="utf-8")
                for kind in KINDS:
                    revisions = re.findall(rf"^\s*['\"]?{kind}['\"]?\s*:\s*['\"]({VERSION})['\"]", text, re.MULTILINE)
                    if not revisions:
                        raise ValueError(f"cannot read {kind} revision in {file}")
                    pins[kind].update(revisions)
    return pins


def puppeteer_open_entries(root):
    lsof = shutil.which("lsof")
    if not lsof:
        raise ValueError("install lsof before sweeping")
    args = [lsof, "-nP", "-w", "-Fn0"]
    if os.geteuid() != 0:
        args[:0] = ["sudo", "-n"]
    result = subprocess.run(args, cwd=root, capture_output=True, check=True, env={**os.environ, "LC_ALL": "C"})
    names = {field[1:] for raw in result.stdout.split(b"\0") if (field := raw.lstrip(b"\n")).startswith(b"n")}
    encoded = os.fsencode(root)
    # The scanner must be able to see the subprocess's own working directory.
    if encoded not in names:
        raise ValueError("lsof could not see the cache directory; check non-interactive sudo and lsof")
    prefix = encoded + b"/"
    return {os.fsdecode(name[len(prefix):].split(b"/", 1)[0]) for name in names if name.startswith(prefix)}


def puppeteer_tree_old(entry, cutoff):
    if entry.lstat().st_mtime >= cutoff:
        return False
    if entry.is_dir():
        for folder, dirs, files in os.walk(entry, onerror=require_walk):
            for name in dirs + files:
                if Path(folder, name).lstat().st_mtime >= cutoff:
                    return False
    return True


def puppeteer_complete(entry, kind, platform):
    executable = kind
    if platform.startswith("mac") and kind == "chrome":
        executable = "Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
    elif platform.startswith("win"):
        executable += ".exe"
    return any(binary.is_file() for binary in entry.glob(f"{kind}-*/{executable}"))


def puppeteer_candidates(root, now, pins):
    kind = root.name
    archive = re.compile(rf"({VERSION})-{kind}-[a-z0-9_-]+\.(?:zip|tar\.(?:gz|bz2|xz)|tgz)")
    newest = {}
    candidates = []
    for entry in sorted(root.iterdir()):
        info = entry.lstat()
        # Current Puppeteer stages an unpack here before publishing it by rename.
        if (entry.name.startswith(".install-tmp-") and not stat.S_ISLNK(info.st_mode)
                and not puppeteer_tree_old(entry, now - DAY)):
            return []
        if info.st_uid != os.getuid():
            continue
        if stat.S_ISREG(info.st_mode) and (match := archive.fullmatch(entry.name)):
            if info.st_mtime < now - DAY:
                candidates.append((entry, match[1], now - DAY, info))
        elif stat.S_ISDIR(info.st_mode) and (match := BUILD.fullmatch(entry.name)):
            platform, version = match.groups()
            if puppeteer_complete(entry, kind, platform):
                key = tuple(map(int, version.split(".")))
                if platform not in newest or key > newest[platform][0]:
                    newest[platform] = (key, entry)
            if pins is not None and version not in pins and info.st_mtime < now - 7 * DAY:
                candidates.append((entry, version, now - 7 * DAY, info))
    keep = {entry for _, entry in newest.values()}
    return [candidate for candidate in candidates if candidate[0] not in keep]


def stamp(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_ctime_ns


def sweep_puppeteer_cache(home, dry):
    cache = home / ".cache/puppeteer"
    if any(path.is_symlink() for path in (cache.parent, cache)):
        raise ValueError("cache path is a symlink")
    roots = [cache / kind for kind in KINDS if not (cache / kind).is_symlink() and (cache / kind).is_dir()]
    now = time.time()
    pins = None
    if any(now - entry.lstat().st_mtime > 7 * DAY and BUILD.fullmatch(entry.name)
           for root in roots for entry in root.iterdir()):
        try:
            pins = puppeteer_pins(home)
        except (OSError, ValueError) as error:
            print(f"Puppeteer: keeping builds; pin scan failed: {error}", file=sys.stderr)
    for root in roots:
        root_stamp = stamp(root)
        candidates = puppeteer_candidates(root, now, pins[root.name] if pins is not None else None)
        candidates = [candidate for candidate in candidates if puppeteer_tree_old(candidate[0], candidate[2])]
        if not candidates:
            continue
        names = {path.name for path in root.iterdir()}
        if stamp(root) != root_stamp or root.is_symlink():
            continue
        # All candidates share this controlled snapshot. Stop using it if the
        # directory changes apart from the entries we removed ourselves.
        opened = puppeteer_open_entries(root)
        if any(name.startswith(".install-tmp-") for name in opened):
            continue
        for entry, version, cutoff, info in candidates:
            if stamp(root) != root_stamp or root.is_symlink():
                break
            if not puppeteer_tree_old(entry, cutoff):
                continue
            # An open archive protects its output directory, and vice versa.
            if any(name.startswith(version + "-") or name.endswith("-" + version) for name in opened):
                continue
            current = entry.lstat()
            if (stamp(root) != root_stamp or root.is_symlink()
                    or (current.st_dev, current.st_ino, current.st_ctime_ns) != (info.st_dev, info.st_ino, info.st_ctime_ns)):
                continue
            if not dry:
                if stat.S_ISDIR(info.st_mode):
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                names.remove(entry.name)
            print(f"{'would remove' if dry else 'removed'} {entry}")
            if not dry:
                changed_root = stamp(root)
                if (changed_root[:2] != root_stamp[:2] or root.is_symlink()
                        or {path.name for path in root.iterdir()} != names):
                    break
                root_stamp = changed_root


if __name__ == "__main__":
    try:
        sweep_puppeteer_cache(Path.home().resolve(), sys.argv[1:] == ["--dry-run"])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Puppeteer: stopped cleanup: {error}", file=sys.stderr)
        sys.exit(1)
