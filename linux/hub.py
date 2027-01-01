"""Install the configured agent hub and register physical checkout paths."""

import json
import os
import re
import subprocess as sp
import sys
import tempfile
import tomllib
from pathlib import Path

from system import claude_defense, install, output, run


def clone(hub, url):
    if hub.is_symlink() or (hub / ".git").is_symlink():
        sys.exit("Use a physical checkout for ~/.claude.")
    if not (hub / ".git").exists():
        # Claude can create runtime files before the first clone. A one-tree
        # merge with an empty index refuses to overwrite an untracked file.
        hub.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=hub.parent) as tmp:
            run("git", "clone", "--no-checkout", "--", url, tmp)
            admin = Path(tmp) / ".git"
            run(
                "git",
                f"--git-dir={admin}",
                f"--work-tree={hub}",
                "read-tree",
                "-m",
                "-u",
                "HEAD",
            )
            admin.rename(hub / ".git")
    git = ("git", "-C", hub)
    if output(*git, "config", "--local", "--get", "remote.origin.url") != url:
        sys.exit(
            "The ~/.claude origin differs from hub in .bench-linux. Check both before syncing."
        )
    hooks = sp.run(
        [*git, "config", "--local", "--get", "core.hooksPath"],
        capture_output=True,
        text=True,
        check=False,
    )
    if hooks.stdout.strip() != ".githooks":
        run(*git, "config", "--local", "core.hooksPath", ".githooks")


TRUSTED_ORIGIN = re.compile(
    r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
    r"hackersandwizards/[a-z0-9_.-]+",
    re.ASCII | re.IGNORECASE,
)


def checkouts(home):
    for root in (home / "dev", home / "opt"):
        if not root.is_dir() or root.is_symlink():
            continue
        for folder, dirs, names in os.walk(root):
            dirs[:] = [
                d
                for d in dirs
                if d not in (".git", ".bench-migrate-backup", "node_modules")
            ]
            repo = Path(folder)
            marker = repo / ".git"
            if marker.is_symlink() or not (marker.is_dir() or ".git" in names):
                continue
            top = sp.run(
                ["git", "-C", repo, "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                check=False,
            )
            if top.returncode or Path(top.stdout.rstrip("\n")) != repo:
                print(
                    f"Skipping {repo}: check Git ownership and checkout root.",
                    file=sys.stderr,
                )
                continue
            origin = sp.run(
                ["git", "-C", repo, "config", "--local", "--get-all", "remote.origin.url"],
                capture_output=True,
                text=True,
                check=False,
            )
            if origin.returncode == 0 and TRUSTED_ORIGIN.fullmatch(origin.stdout.removesuffix("\n")):
                yield repo


def trust_codex(path, paths):
    text = path.read_text() if path.exists() else ""
    projects = tomllib.loads(text).get("projects", {})
    for repo in paths:
        if repo in projects:
            if projects[repo].get("trust_level") != "trusted":
                sys.exit(f"Review existing Codex trust for {repo} in {path}.")
            continue
        text += f'\n[projects.{json.dumps(repo, ensure_ascii=False)}]\ntrust_level = "trusted"\n'
    tomllib.loads(text)
    install(path, text, 0o600)


def trust_json(path, paths, tool):
    content = path.read_text() if path.exists() else "{}"
    data = json.loads(content)
    if tool == "agy":
        trusted = data.setdefault("trustedWorkspaces", [])
        trusted.extend(repo for repo in paths if repo not in trusted)
    else:
        for repo in paths:
            if tool == "pi":
                entry, key = data, repo
            else:
                entry = data.setdefault("projects", {}).setdefault(repo, {})
                key = "hasTrustDialogAccepted"
            if entry.get(key) is False:
                sys.exit(f"Review existing {tool} trust for {repo} in {path}.")
            entry[key] = True
    if data != json.loads(content):
        install(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", 0o600)


def trust(home, repos):
    paths = sorted(map(str, repos))
    defense = claude_defense(home)
    trust_codex(home / ".codex/config.toml", paths)
    trust_json(home / ".pi/agent/trust.json", paths, "pi")
    trust_json(home / ".gemini/antigravity-cli/settings.json", paths, "agy")
    trust_json(home / ".claude.json", paths, "claude")
    for path in [
        home / ".claude/.claude.json",
        *(home / ".claude-swap-backup/configs").glob("*.json"),
    ]:
        if path.exists():
            trust_json(path, paths, "claude")
    if defense:
        trust_json(defense / ".claude.json", paths, "claude")
    configs = (
        "mise.toml",
        ".mise.toml",
        ".tool-versions",
        ".config/mise.toml",
        ".config/mise/config.toml",
        "mise.local.toml",
        ".mise.local.toml",
        ".mise/config.toml",
        "mise/config.toml",
    )
    for repo in paths:
        root = Path(repo)
        if (
            any((root / name).is_file() for name in configs)
            or any(root.glob("mise.*.toml"))
            or any(root.glob(".config/mise/conf.d/*.toml"))
        ):
            run("mise", "trust", repo)


def trust_claude_defense(home):
    """Grant ~/.claude-defense the checkouts hub trusts and those ~/.claude already accepted."""
    defense = claude_defense(home)
    if defense is None:
        sys.exit("Run bench-claude-defense to create ~/.claude-defense first.")
    repos = {home / ".claude", Path(__file__).resolve().parents[1], *checkouts(home)}
    accepted = home / ".claude/.claude.json"
    if accepted.exists():
        for name, entry in json.loads(accepted.read_text()).get("projects", {}).items():
            repo = Path(name)
            if (entry.get("hasTrustDialogAccepted") is True and repo.is_dir()
                    and any(root in repo.parents for root in (home / "dev", home / "opt"))):
                repos.add(repo)
    trust_json(defense / ".claude.json", sorted(map(str, repos)), "claude")


def main():
    if sys.argv[1:] == ["--claude-defense"]:
        trust_claude_defense(Path.home().resolve())
        return
    url = json.load(sys.stdin).get("hub")
    if not url:
        return
    home = Path.home().resolve()
    hub = home / ".claude"
    clone(hub, url)
    git = ("git", "-C", hub)
    if output(*git, "branch", "--show-current") != "main":
        sys.exit("Switch ~/.claude to main before running the hub sync.")
    try:
        run(*git, "fetch", "origin")
        run(*git, "merge", "--ff-only", "origin/main")
    except sp.CalledProcessError:
        sys.exit(
            "Hub sync stopped. Check Git access and fast-forward ~/.claude to origin/main before retrying."
        )
    sp.run(["bun", "install", "--frozen-lockfile"], cwd=hub, check=True)
    sp.run(["bash", "scripts/sync-agent-config.sh"], cwd=hub, check=True)
    trust(home, {hub, Path(__file__).resolve().parents[1], *checkouts(home)})


if __name__ == "__main__":
    main()
