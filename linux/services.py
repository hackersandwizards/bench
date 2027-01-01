"""Install user services after the tools and optional system policy."""

import json
import os
import re
import shutil
import subprocess as sp
import sys
import tomllib
from pathlib import Path

from system import (
    BACKUP_SCHEDULE,
    T3_IPV6_REJECT,
    claude_defense,
    install,
    lan_rule,
    output,
    read_settings,
    run,
)

HERE = Path(__file__).resolve().parent
CSWAP = """[Unit]
Description=Automatic Claude account switching

[Service]
ExecStart=/usr/bin/env cswap auto
Restart=on-failure
RestartSec=60

[Install]
WantedBy=default.target
"""

# Keep explicit local opt-ins when filling missing defaults.
LOCAL_ENV = {"CHROME_MCP_SEED_DOMAINS", "T3CODE_TELEMETRY_ENABLED", "T3CODE_OTEL_SDK_DISABLED"}

# The values service.env sets for T3, for the commands Codex runs.
CODEX_ENV = {
    "NODE_DISABLE_COMPILE_CACHE": "1",
    "BUN_RUNTIME_TRANSPILER_CACHE_PATH": "0",
    "QONTO_CLI_STORE_CLEARTEXT": "1",
}


def codex_env(path):
    text = path.read_text() if path.exists() else ""
    current = tomllib.loads(text).get("shell_environment_policy", {}).get("set", {})
    missing = {key: value for key, value in CODEX_ENV.items() if current.get(key) != value}
    if not missing:
        return False
    for key in missing.keys() & current.keys():
        sys.exit(f"Review {key} under [shell_environment_policy.set] in {path}.")
    lines = "".join(f'{key} = "{value}"\n' for key, value in missing.items())
    header = re.search(r"^\[shell_environment_policy\.set\][ \t]*\n", text, re.MULTILINE)
    if header:
        text = text[: header.end()] + lines + text[header.end() :]
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "\n[shell_environment_policy.set]\n" + lines
    tomllib.loads(text)
    return install(path, text, 0o600)


def configure(home):
    cache = Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache")
    path = ":".join(
        map(
            str,
            [
                HERE.parent / "bin",
                home / ".local/bin",
                home / ".t3/bin",
                home / ".bun/bin",
                home / ".local/share/mise/shims",
                "/usr/local/bin",
                "/usr/bin",
                "/bin",
                # Arch's /etc/profile.d/perlbin.sh adds these for login shells only.
                "/usr/bin/site_perl",
                "/usr/bin/vendor_perl",
                "/usr/bin/core_perl",
            ],
        )
    )
    if not cache.is_absolute() or re.search(r'[\r\n"\\$]', path + str(cache)):
        sys.exit(
            "Use absolute paths without quotes, backslashes, newlines or $ for bench and caches."
        )
    (cache / "claude-code-tmp").mkdir(parents=True, exist_ok=True)
    env = home / ".t3/service.env"
    template = (
        (HERE / "service.env.example")
        .read_text()
        .replace("@CACHE@", str(cache))
        .replace("@HOME@", str(home))
    )
    content = env.read_text() if env.exists() else ""
    for entry in template.splitlines():
        key = entry.partition("=")[0]
        pattern = rf"^[ \t]*(?:export[ \t]+)?{key}[ \t]*=.*$"
        if re.search(pattern, content, re.MULTILINE):
            if key not in LOCAL_ENV:
                content = re.sub(pattern, entry, content, flags=re.MULTILINE)
        else:
            if content and not content.endswith("\n"):
                content += "\n"
            content += entry + "\n"
    env_changed = install(env, content, 0o600)
    codex_env(home / ".codex/config.toml")
    config = home / ".config"
    manager_env = f'PATH="{path}"\n' + "".join(f"{key}={value}\n" for key, value in CODEX_ENV.items())
    path_changed = install(config / "environment.d/90-bench.conf", manager_env)
    unit_changed = install(config / "systemd/user/cswap.service", CSWAP)
    return env_changed, path_changed, unit_changed


def configure_backup(home, backup, *, online):
    schedule = backup.get("schedule", BACKUP_SCHEDULE)
    script = str(HERE / "bin/bench-backup")
    if re.search(r'[\r\n"\\$]', script):
        sys.exit("Use a bench path without quotes, backslashes, newlines or $ for backups.")
    script = script.replace("%", "%%")
    if online and sp.call(
        ["systemd-analyze", "calendar", "--", schedule], stdout=sp.DEVNULL, stderr=sp.DEVNULL,
    ):
        sys.exit("Set backup.schedule to a valid systemd OnCalendar expression in .bench-linux.")
    units = home / ".config/systemd/user"
    service_changed = install(units / "bench-backup.service", f"""[Unit]
Description=Bench restic backup

[Service]
Type=oneshot
Nice=15
IOSchedulingClass=idle
TimeoutStartSec=2h
ExecStart="{script}" run
""", 0o644)
    timer_changed = install(units / "bench-backup.timer", f"""[Unit]
Description=Bench restic backup schedule

[Timer]
OnCalendar={schedule}
Persistent=true
RandomizedDelaySec=15m

[Install]
WantedBy=timers.target
""", 0o644)
    if online:
        manager = ("systemctl", "--user")
        timer = "bench-backup.timer"
        if service_changed or timer_changed:
            run(*manager, "daemon-reload")
        if sp.call([*manager, "is-enabled", "--quiet", timer]):
            run(*manager, "enable", "--now", timer)
        elif sp.call([*manager, "is-active", "--quiet", timer]):
            run(*manager, "start", timer)
        elif timer_changed:
            run(*manager, "restart", timer)


def connect(account):
    request = sp.run(
        ["t3", "connect", "request", "status", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if request.returncode:
        if "No T3 Connect request" not in request.stderr + request.stdout:
            sys.exit("Run t3 connect request status to diagnose the request failure.")
        # Keep the pairing code out of installer logs.
        sp.run(
            ["t3", "connect", "--for", account, "--json"], stdout=sp.DEVNULL, check=True
        )
    elif json.loads(request.stdout)["status"] not in ("pending", "approved", "linked"):
        sys.exit(
            "Review t3 connect request status and request a new link with t3 connect --for EMAIL."
        )
    print(
        "Check t3 connect request status and approve the matching code on a signed-in device."
    )


def require_outside_t3():
    try:
        cgroup = Path("/proc/self/cgroup").read_text()
    except OSError:
        if sys.platform == "linux":
            sys.exit("Cannot identify the calling systemd unit; run service setup outside T3.")
        return
    if re.search(r"/(?:t3code\.service|app-t3code-agents\.slice)(?:/|$)", cgroup, re.MULTILINE):
        sys.exit("T3 service changes deferred; run service setup from a shell outside T3.")


def configure_t3_firewall(rule):
    sudo = ("sudo", "-n")
    ufw = output(*sudo, "ufw", "status", "verbose")
    if "Status: active" not in ufw or "Default: deny (incoming)" not in ufw:
        sys.exit(
            "Enable system policy or configure ufw to deny incoming traffic before LAN access."
        )
    added = output(*sudo, "ufw", "show", "added").splitlines()
    if rule not in added:
        run(*sudo, *rule.split())
    if T3_IPV6_REJECT not in added:
        run(*sudo, "ufw", "reject", "from", "::/0", "to", "any", "port", "3773",
            "proto", "tcp", "comment", "bench-t3-ipv6")


def activate(user, home, rule, account, changes):
    require_outside_t3()
    t3 = shutil.which("t3")
    if t3 is None:
        sys.exit(
            "T3 CLI missing from PATH. Re-run install.sh to install it before starting services."
        )
    env_changed, path_changed, unit_changed = changes
    sudo = ("sudo", "-n")
    manager = ("systemctl", "--user")
    configure_t3_firewall(rule)
    if output("loginctl", "show-user", user, "-p", "Linger", "--value") != "yes":
        run(*sudo, "loginctl", "enable-linger", user)
    if sp.call(["systemctl", "is-enabled", "--quiet", "docker"]) or sp.call(
        ["systemctl", "is-active", "--quiet", "docker"]
    ):
        run(*sudo, "systemctl", "enable", "--now", "docker")
    if path_changed or unit_changed:
        run(*manager, "daemon-reload")
    if unit_changed and not sp.call(
        [*manager, "is-active", "--quiet", "cswap.service"]
    ):
        run(*manager, "restart", "cswap.service")
    if sp.call([*manager, "is-enabled", "--quiet", "cswap.service"]) or sp.call(
        [*manager, "is-active", "--quiet", "cswap.service"]
    ):
        run(*manager, "enable", "--now", "cswap.service")
    status = json.loads(output("t3", "status", "--json"))
    if status["lan"]["hostOverride"] or status["service"]["otherBaseDir"]:
        sys.exit(
            "Remove T3CODE_HOST and check the installed T3 service home before enabling LAN."
        )
    protected = home / ".config/systemd/user/t3code.service.d/90-t3code-protect.conf"
    protect = not protected.exists()
    if protect:
        sp.run(
            ["t3", "service", "protect", "--yes"], start_new_session=True, check=True
        )
    run("t3", "service", "install")
    if not status["lan"]["enabled"] or status["lan"]["inheritedDefault"]:
        run("t3", "up", "--lan")
    elif status["service"]["installed"] and (env_changed or path_changed or protect):
        run("t3", "service", "restart")
    if not status["service"]["installed"] or protect:
        run(
            *sudo,
            t3,
            "browser",
            "setup",
            "--base-dir",
            str(home / ".t3"),
        )
    providers(manager, home)
    if not (status["connect"] or {}).get("enabled"):
        connect(account)


def claude_providers(settings, home, *, defense_only=False):
    env = {
        **os.environ,
        "T3_CLAUDE_DEFENSE_DIR": str(claude_defense(home) or ""),
        "T3_CLAUDE_DEFENSE_ONLY": "1" if defense_only else "",
    }
    return json.loads(sp.run(
        ["jaq", "-f", str(HERE.parent / "bin/t3-claude-provider.jaq")],
        input=json.dumps(settings), text=True, capture_output=True, check=True, env=env,
    ).stdout)


def claude_defense_provider(manager, home):
    """Add the Claude Defense provider and leave every other T3 setting alone."""
    path = home / ".t3/userdata/settings.json"

    def merge():
        current = json.loads(path.read_text()) if path.exists() else {}
        return current, claude_providers(current, home, defense_only=True)

    current, settings = merge()
    if settings == current:
        return
    require_outside_t3()
    query = sp.run(
        [*manager, "is-active", "t3code.service"], capture_output=True, text=True, check=False,
    )
    state = query.stdout.strip()
    if state in ("active", "activating", "reloading"):
        running = True
    elif state in ("inactive", "failed"):
        running = False
    else:
        detail = state or query.stderr.strip() or f"exit {query.returncode}"
        sys.exit(
            f"Cannot change T3 settings while t3code.service is {detail}; "
            "wait or check systemctl --user status t3code.service."
        )
    if running:
        run(*manager, "stop", "t3code.service")
    try:
        # T3 may have saved a setting until it stopped.
        install(path, json.dumps(merge()[1], indent=2) + "\n")
    finally:
        if running:
            run(*manager, "start", "t3code.service")


def providers(manager, home):
    """Apply shared T3 preferences and configure providers."""
    path = home / ".t3/userdata/settings.json"
    bindings = path.with_name("keybindings.json")
    current = json.loads(path.read_text()) if path.exists() else {}
    baseline = json.loads((HERE / "t3-settings.json").read_text())
    settings = {**current, **baseline}
    local_pi = (current.get("providerModelPreferences") or {}).get("pi", {})
    if "modelOrder" in local_pi:
        settings["providerModelPreferences"]["pi"]["modelOrder"] = local_pi["modelOrder"]
    instances = dict(current.get("providerInstances", {}))
    for name, label in {"pi": "Pi", "antigravity": "Antigravity"}.items():
        existing = instances.get(name, {})
        if not existing.get("enabled"):
            instances[name] = {
                "driver": name, "displayName": label, **existing, "enabled": True,
            }
    settings["providerInstances"] = instances
    settings = claude_providers(settings, home)

    shared_bindings = (HERE / "t3-keybindings.json").read_text()
    bindings_changed = (
        not bindings.exists() or json.loads(bindings.read_text()) != json.loads(shared_bindings)
    )
    if settings == current and not bindings_changed:
        return
    # T3 keeps its settings in memory: write them while the service is stopped.
    require_outside_t3()
    run(*manager, "stop", "t3code.service")
    try:
        if settings != current:
            install(path, json.dumps(settings, indent=2) + "\n")
        if bindings_changed:
            install(bindings, shared_bindings)
    finally:
        run(*manager, "start", "t3code.service")


def disable_secret_service():
    manager = ("systemctl", "--user")
    run(
        *manager, "mask", "--now",
        "gnome-keyring-daemon.socket", "gnome-keyring-daemon.service",
    )
    run(*manager, "reload", "dbus.service")
    # D-Bus may already have launched a separate transient service.
    run(*manager, "stop", "dbus-*-org.freedesktop.secrets@*.service")


def disable_desktop_portal():
    # Without a signed-in display the GTK backend fails on every boot.
    unit = "xdg-desktop-portal-gtk.service"
    run("systemctl", "--user", "mask", "--now", unit)
    if sp.call(["systemctl", "--user", "is-failed", "--quiet", unit]) == 0:
        run("systemctl", "--user", "reset-failed", unit)


def main():
    if sys.argv[1:] == ["--disable-secret-service"]:
        disable_secret_service()
        return
    if sys.argv[1:] == ["--disable-desktop-portal"]:
        disable_desktop_portal()
        return
    if sys.argv[1:] == ["--codex-env"]:
        codex_env(Path.home() / ".codex/config.toml")
        return
    if sys.argv[1:] == ["--claude-defense"]:
        claude_defense_provider(("systemctl", "--user"), Path.home())
        return
    settings = read_settings(sys.stdin)
    account = settings.get("t3_account")
    if account and (not re.fullmatch(r"[^@\s-][^@\s]*@[^@\s]+", account) or not settings.get("lan")):
        sys.exit("Set t3_account and lan together in .bench-linux.")
    online = Path("/run/systemd/system").is_dir()
    home = Path.home()
    if backup := settings.get("backup"):
        configure_backup(home, backup, online=online)
    if not account:
        return
    rule = lan_rule(settings)
    if online:
        require_outside_t3()
    os.environ["LC_ALL"] = "C"
    user = output("id", "-un")
    if "docker" not in output("id", "-nG", user).split():
        run("sudo", "-n", "usermod", "-aG", "docker", user)
    changes = configure(home)
    if online:
        activate(user, home, rule, account, changes)


if __name__ == "__main__":
    main()
