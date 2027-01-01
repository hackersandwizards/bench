"""Prune stale project entries without displaying paths or settings."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from functools import partial
from pathlib import Path


def missing(path):
    path = Path(path).expanduser()
    if not path.is_absolute():
        return False
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        pass
    return False


def encode(name):
    return re.sub(r"[^a-zA-Z0-9]", "-", name)


def encoded_path_exists(name):
    # Walk only components that could produce the next part of the name.
    # A dash can stand for a slash or for any non-alphanumeric character.
    # A directory we cannot inspect leaves the result indeterminate, so keep it.
    pending = [(Path("/"), name[1:])]
    while pending:
        parent, suffix = pending.pop()
        if not suffix:
            return True
        try:
            with os.scandir(parent) as entries:
                for entry in entries:
                    part = encode(entry.name)
                    target = suffix
                    if sys.platform == "darwin":
                        part, target = part.lower(), target.lower()
                    if part == target:
                        return True
                    if target.startswith(part + "-") and entry.is_dir():
                        pending.append((Path(entry.path), suffix[len(part) + 1:]))
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            return True
    return False


def snapshot(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def replace(path, stamp, render):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".bench-clean-", delete=False) as out:
        try:
            render(out)
            out.close()
            if snapshot(path) != stamp:
                raise RuntimeError("store changed")
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def jaq(path, expression, *args, stdout=subprocess.PIPE):
    return subprocess.run(
        ["jaq", *args, expression, str(path)], stdout=stdout, stderr=subprocess.DEVNULL,
        check=True,
    ).stdout


def claude_config(path, stamp, dry):
    keys = json.loads(jaq(path, "(.projects // {}) | keys"))
    stale = [key for key in keys if missing(key)]
    if stale and not dry:
        replace(path, stamp, lambda out: jaq(
            path, "delpaths($paths)", "--argjson", "paths",
            json.dumps([["projects", key] for key in stale]), stdout=out,
        ))
    return len(keys), len(stale)


def codex_config(path, stamp, dry):
    original = path.read_bytes().decode("utf-8")
    config = tomllib.loads(original)
    projects = config.get("projects", {})
    stale = {key for key in projects if missing(key)}
    if stale:
        # Keep the original text outside project tables. Check the parsed result
        # before committing the edit, including TOML with multiline strings.
        boundaries = list(re.finditer(r"(?m)^[ \t]*\[", original))
        remove = []
        for start, end in zip(boundaries, [*boundaries[1:], None]):
            block = original[start.start():end.start() if end else len(original)]
            if not re.match(r"[ \t]*\[\s*projects\s*\.", block):
                continue
            try:
                keys = tomllib.loads(block).get("projects", {})
            except ValueError:
                continue
            if len(keys) == 1 and keys.keys() <= stale:
                # Comments and blank lines at the end can belong to the next table.
                lines = block.splitlines(keepends=True)
                while len(lines) > 1 and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
                    lines.pop()
                remove.append((start.start(), start.start() + sum(map(len, lines))))
        updated = original
        for start, end in reversed(remove):
            updated = updated[:start] + updated[end:]
        expected = {key: value for key, value in projects.items() if key not in stale}
        parsed = tomllib.loads(updated)
        if parsed.pop("projects", {}) != expected or parsed != {
            key: value for key, value in config.items() if key != "projects"
        }:
            raise RuntimeError("unsupported Codex projects layout")
        if not dry:
            replace(path, stamp, lambda out: out.write(updated.encode("utf-8")))
    return len(projects), len(stale)


def directory_stores(root, _stamp, dry, *, probes=False):
    total = removed = 0
    cutoff = time.time() - 86400
    for entry in root.iterdir():
        name = entry.name
        if probes:
            if not name.startswith("fswatch-probe-"):
                continue
        elif not re.fullmatch(r"-[a-zA-Z0-9-]*", name):
            continue
        try:
            stamp = snapshot(entry)
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(stamp[2]):
            continue
        total += 1
        # Leave names that could have been truncated rather than encoded directly.
        stale = stamp[4] < cutoff * 1e9 if probes else (
            len(name) < 200 and not encoded_path_exists(name)
        )
        if stale and (dry or snapshot(entry) == stamp):
            if not dry:
                shutil.rmtree(entry)
            removed += 1
    return total, removed


def report(label, path, anchor, is_dir, sweep, dry):
    try:
        for folder in path.parents:
            if folder == anchor.parent:
                break
            if folder.is_symlink() and folder != anchor:
                raise RuntimeError("symlinked parent")
        try:
            stamp = snapshot(path)
        except FileNotFoundError:
            total, removed = 0, 0
        else:
            if not (stat.S_ISDIR if is_dir else stat.S_ISREG)(stamp[2]):
                raise RuntimeError("unexpected file type")
            total, removed = sweep(path, stamp, dry)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"{label}: cleanup incomplete ({type(error).__name__})", file=sys.stderr)
        return False
    verb = "would remove" if dry else "removed"
    print(f"{label}: {verb} {removed} ({total} before, {total - removed} after)")
    return True


def main():
    dry = "--dry-run" in sys.argv[1:]
    home = Path.home()
    default_tmp = (home / "Library/Caches" if sys.platform == "darwin" else
                   Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache")) / "claude-code-tmp"
    tmp = Path(os.environ.get("CLAUDE_CODE_TMPDIR") or default_tmp).absolute()
    claude_tmp = tmp / f"claude-{os.getuid()}"
    stores = [
        ("Claude ~/.claude.json project keys", home / ".claude.json", home, False, claude_config),
        ("Claude ~/.claude/.claude.json project keys", home / ".claude/.claude.json", home, False, claude_config),
        ("Claude ~/.claude-defense/.claude.json project keys", home / ".claude-defense/.claude.json", home, False, claude_config),
        ("Codex project trust", home / ".codex/config.toml", home, False, codex_config),
        ("Claude project folders", home / ".claude/projects", home, True, directory_stores),
        ("Claude Defense project folders", home / ".claude-defense/projects", home, True, directory_stores),
        ("Claude CLI cache project folders", home / ".cache/claude-cli-nodejs", home, True, directory_stores),
        ("Claude temp project folders", claude_tmp, tmp.parent, True, directory_stores),
        ("Claude temp fswatch probes", claude_tmp, tmp.parent, True, partial(directory_stores, probes=True)),
    ]
    success = True
    for label, path, anchor, is_dir, sweep in stores:
        success = report(label, path, anchor, is_dir, sweep, dry) and success
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
