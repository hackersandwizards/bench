"""Target half of bench-migrate. Runs from stdin data over SSH or locally."""

import json
import os
import subprocess as sp
import sys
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
        if path.exists() and directory != path.is_dir():
            sys.exit(f"file/directory mismatch at {path}")
        if any(path == p or path in p.parents or p in path.parents for p in paths):
            sys.exit(f"overlapping target: {path}")
        paths.append(path)
    print(json.dumps([str(p) for p in paths]))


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
    for action in ("trust", "install"):
        sp.run(["mise", action], cwd=repo, check=True)
    if (repo / "bun.lock").is_file():
        sp.run(["bun", "install"], cwd=repo, check=True)
    package = repo / "package.json"
    if package.is_file() and "setup" in json.loads(package.read_text()).get("scripts", {}):
        sp.run(["bun", "run", "setup"], cwd=repo, check=True)
    elif (repo / "setup").is_file():
        sp.run(["./setup"], cwd=repo, check=True)


def main():
    step, rows, iconv = json.load(sys.stdin)
    if step == "paths":
        if iconv and b"iconv" not in sp.check_output(["rsync", "--version"]).replace(b"no iconv", b""):
            sys.exit("install rsync with iconv on the target")
        destinations(rows)
        return
    checkouts = [(Path(p), Path(a), links) for p, a, links in rows]
    if step == "deps":
        home = Path.home()
        os.environ["PATH"] = f"{home}/.local/bin:{home}/.local/share/mise/shims:{os.environ['PATH']}"
    for repo, admin, _ in checkouts:
        for path in (repo / ".git", admin):
            if path.resolve(strict=True) != path:
                sys.exit(f"refusing symlink at {path}")
        print(f"{step}: {repo}", flush=True)
        if step == "verify":
            # The .git file still points at the source until repair.
            git = ["git", f"--git-dir={admin}", f"--work-tree={repo}"]
            sp.run([*git, "fsck", "--connectivity-only"], cwd=repo, check=True)
            status = sp.check_output([*git, "--no-optional-locks", "status", "--porcelain"], cwd=repo)
            print(f"  status={len(status.splitlines())}", flush=True)
            if (admin / "lfs/objects").is_dir():
                sp.run([*git, "lfs", "fsck"], cwd=repo, check=True)
        elif step == "deps":
            actual = sp.check_output(["git", "rev-parse", "--absolute-git-dir"], cwd=repo)
            if Path(os.fsdecode(actual).rstrip("\n")) != admin:
                sys.exit(f"run repair before deps in {repo}")
            deps(repo)
    if step == "repair":
        repair(checkouts)


try:
    main()
except (OSError, ValueError, sp.CalledProcessError) as error:
    sys.exit(str(error))
