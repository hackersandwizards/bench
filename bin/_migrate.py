"""Target half of bench-migrate. Runs from stdin data over SSH or locally."""

import json
import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path


def destinations(rows):
    paths = []
    home = Path.home().resolve()
    for raw, directory in rows:
        path = Path(raw).expanduser()
        if path.is_symlink() or path.resolve() != path:
            sys.exit(f"use a physical target path: {path.resolve()}")
        if path == home or path in home.parents or path.parent == Path("/"):
            sys.exit(f"choose a dedicated target below {path}")
        root = path if directory else path.parent
        if (root / ".bench-migrate-backup").is_symlink():
            sys.exit(f"refusing a linked backup directory in {root}")
        if path.exists() and directory != path.is_dir():
            sys.exit(f"file/directory mismatch at {path}")
        if any(path == p or path in p.parents or p in path.parents for p in paths):
            sys.exit(f"overlapping target: {path}")
        paths.append(path)
    print(json.dumps([[str(p) for p in paths], sys.platform]))


def repair(checkouts):
    for repo, admin, registered in checkouts:
        if admin != repo / ".git":
            continue
        links = {a: p for p, a, _ in checkouts if a.parent == admin / "worktrees"}
        for name, old in registered.items():
            entry = admin / "worktrees" / name
            backlink = entry / "gitdir"
            if not backlink.exists():
                continue
            if backlink.resolve() != backlink:
                sys.exit(f"refusing symlink at {backlink}")
            # A local copy still sees the originals. Break both old links
            # before Git can repair the source instead of the copy.
            if entry in links:
                path = links[entry] / ".git"
                pointer = f"gitdir: {entry}\n"
                if path.read_text() != pointer:
                    path.write_text(pointer)
            elif backlink.read_text() == old:
                path = entry / "missing"
            else:
                continue
            if backlink.read_text() != f"{path}\n":
                backlink.write_text(f"{path}\n")
        sp.run(["git", "worktree", "repair", *links.values()], cwd=repo, check=True)
        sp.run(["git", "worktree", "prune", "--expire", "now"], cwd=repo, check=True)


def deps(repo):
    def owned(name):
        path = repo / name
        return path.is_file() and path.resolve() == path

    for name in (
        "mise.toml",
        ".mise.toml",
        "mise.local.toml",
        ".mise.local.toml",
        ".config/mise.toml",
        ".config/mise/config.toml",
    ):
        if owned(name):
            sp.run(["mise", "trust", str(repo / name)], cwd=repo, check=True)
    sp.run(["mise", "install"], cwd=repo, check=True)
    if owned("bun.lock"):
        sp.run(["bun", "install"], cwd=repo, check=True)
    package = repo / "package.json"
    if owned("package.json") and json.loads(package.read_text()).get("scripts", {}).get(
        "setup"
    ):
        sp.run(["bun", "run", "setup"], cwd=repo, check=True)
    elif owned("setup") and os.access(repo / "setup", os.X_OK):
        sp.run(["./setup"], cwd=repo, check=True)


def claude(settings):
    """Merge the source's chosen settings into each Claude config here."""
    home, source = str(Path.home()), settings["home"]

    def mapped(path):
        if path == source or path.startswith(source + "/"):
            return home + path[len(source) :]
        return path

    projects = {mapped(p): v for p, v in settings["projects"].items()}
    for config in (Path.home() / ".claude/.claude.json", Path.home() / ".claude.json"):
        if not config.is_file():
            continue
        config = config.resolve()
        data = json.loads(config.read_text())
        changed = {k for k, v in settings["global"].items() if data.get(k) != v}
        data.update(settings["global"])
        for path, chosen in projects.items():
            if not Path(path).is_dir():
                continue
            project = data.setdefault("projects", {}).setdefault(path, {})
            changed |= {
                f"{path}: {k}" for k, v in chosen.items() if project.get(k) != v
            }
            project.update(chosen)
        if changed:
            # Claude Code re-reads the file before it writes: a rename is safe
            # beside a running session, and no reader sees half a file.
            tmp = config.with_name(f"{config.name}.bench-migrate-{os.getpid()}")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w") as out:
                    json.dump(data, out, indent=2, ensure_ascii=False)
                os.replace(tmp, config)
            finally:
                tmp.unlink(missing_ok=True)
        print(f"claude: {config}: {len(changed)} setting(s) changed", flush=True)
        for key in sorted(changed):
            print(f"  {key}", flush=True)


def receive_gws():
    os.umask(0o077)
    payload, marker, rest = sys.stdin.buffer.read().rpartition(b"\nbench-gws-complete\n")
    if not marker or rest:
        sys.exit("incomplete gws export")
    if not isinstance(json.loads(payload), dict):
        sys.exit("invalid gws export")
    path = Path.home() / ".config/gws/credentials.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        sys.exit("expected a regular credentials file")

    def replace(dest, data):
        fd, tmp = tempfile.mkstemp(prefix=".credentials.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            os.replace(tmp, dest)
        finally:
            Path(tmp).unlink(missing_ok=True)

    if path.exists():
        replace(path.with_suffix(".json.bak"), path.read_bytes())
    replace(path, payload)


def main():
    if sys.argv[1:] == ["gws"]:
        receive_gws()
        return
    step, rows, iconv = json.load(sys.stdin)
    if step == "claude":
        claude(rows)
        return
    if step == "paths":
        if iconv and b"iconv" not in sp.check_output(["rsync", "--version"]).replace(
            b"no iconv", b""
        ):
            sys.exit("install rsync with iconv on the target")
        destinations(rows)
        return
    checkouts = [(Path(p), Path(a), links) for p, a, links in rows]
    if step == "deps":
        home = Path.home()
        os.environ["PATH"] = (
            f"{home}/.local/bin:{home}/.local/share/mise/shims:{os.environ['PATH']}"
        )
    for repo, admin, _ in checkouts:
        for path in (repo / ".git", admin):
            if path.resolve(strict=True) != path:
                sys.exit(f"refusing symlink at {path}")
        print(f"{step}: {repo}", flush=True)
        if step == "verify":
            # The .git file still points at the source until repair.
            git = ["git", f"--git-dir={admin}", f"--work-tree={repo}"]
            sp.run([*git, "fsck", "--connectivity-only"], cwd=repo, check=True)
        elif step == "deps":
            actual = sp.check_output(
                ["git", "rev-parse", "--absolute-git-dir"], cwd=repo
            )
            if Path(os.fsdecode(actual).rstrip("\n")) != admin:
                sys.exit(f"run repair before deps in {repo}")
            deps(repo)
    if step == "repair":
        repair(checkouts)


try:
    main()
except (OSError, ValueError, sp.CalledProcessError) as error:
    sys.exit(str(error))
