"""Install the pinned Strata CLI and RX 9070 XT engine without activating T3."""

import argparse
import hashlib
import json
import os
import platform
import pwd
import re
import sys
import tarfile
import tempfile
from pathlib import Path

from system import output, run

RELEASE = "https://github.com/Niko1221/Strata/releases/download/v0.2.34"
VERSION = "0.1.84"
CONTROL = (
    f"strata-control-{VERSION}-linux-x86_64.tar.gz",
    "31dba1e9187041191e783fcfb5c0c9c1e65d96351fcad913d6f6f0851fc609c7",
)
ENGINE = (
    f"strata-engine-{VERSION}-linux-x86_64-hip-rx9070.tar.gz",
    "88105507f472ea843847384dca958a9478e04d930bf3de31ef91f087d6e12650",
)
SUDO = ("sudo", "-n")


def executable(path):
    return path.is_file() and os.access(path, os.X_OK)


def install_archive(asset, dest, entry):
    name, digest = asset
    stamp = dest / ".bench-sha256"
    if dest.exists() or dest.is_symlink():
        if stamp.is_file() and stamp.read_text() == digest and executable(dest / entry):
            return
        sys.exit(f"Move {dest} aside before installing the verified Strata package.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        archive = Path(tmp) / name
        run(
            "curl", "-fsSL", "--connect-timeout", "15", "--speed-limit", "1024",
            "--speed-time", "60", "--output", str(archive), f"{RELEASE}/{name}",
        )
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                sys.exit(f"SHA256 mismatch for {name}; check the pinned release before retrying.")
        with tarfile.open(archive, "r:gz") as bundle:
            unpacked = Path(tmp) / "bundle"
            bundle.extractall(unpacked, filter="data")
        if not executable(unpacked / entry):
            sys.exit(f"{name} has no executable {entry}; check the pinned release.")
        (unpacked / stamp.name).write_text(digest)
        unpacked.rename(dest)


def point_link(link, target):
    if link.is_symlink() and link.readlink() == target:
        return
    if not link.is_symlink() and link.exists():
        sys.exit(f"Move {link} aside before installing the Strata link.")
    link.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=link.parent) as tmp:
        pending = Path(tmp) / link.name
        pending.symlink_to(target)
        pending.replace(link)


def service_unit(user, data):
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*", user):
        sys.exit("Run Strata setup as a regular account with a systemd-compatible username.")
    if not data.is_absolute() or any(char in str(data) for char in "\r\n"):
        sys.exit("Use an absolute XDG_DATA_HOME without line breaks for Strata.")
    data = str(data).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    # oomd honors avoid for root-owned cgroups under root-owned monitored slices.
    return f"""[Unit]
Description=Strata local inference

[Service]
User={user}
WorkingDirectory=~
Environment="BENCH_STRATA_DATA={data}"
ManagedOOMPreference=avoid
Restart=on-failure
RestartSec=5
# Read service.env as User=, not with the root system manager's EnvironmentFile=.
ExecStart=:/bin/bash -c 'env="$HOME/.config/strata/service.env"; if [[ -f "$env" ]]; then source "$env" || exit; fi; if [[ -z "${{STRATA_PROFILE:-}}" ]]; then echo "Set STRATA_PROFILE in $env before starting Strata."; exit 0; fi; export STRATA_COMPONENTS_DIR="$BENCH_STRATA_DATA/components" STRATA_ENGINE_BACKEND=hip; exec "$BENCH_STRATA_DATA/terminal/{VERSION}/bin/strata" serve "${{STRATA_EXTRA_ARGS[@]}}" --profile "$STRATA_PROFILE" --host 127.0.0.1 --port 8002'

[Install]
WantedBy=multi-user.target
"""


def setup_strata(user, home, data):
    unit = service_unit(user, data)
    link = home / ".local/bin/strata"
    current = data / "terminal/current"
    if (link.exists() or link.is_symlink()) and (
        not link.is_symlink() or link.readlink() != current / "bin/strata"
    ):
        sys.exit(f"Move the existing {link} aside before installing Strata.")
    if "render" not in output("id", "-nG", user).split():
        run(*SUDO, "usermod", "-aG", "render", user)
    control = data / "terminal" / VERSION
    engine = data / "components/engine" / f"{VERSION}-linux-x86_64-hip-rx9070"
    install_archive(CONTROL, control, "bin/strata")
    install_archive(ENGINE, engine, "strata")
    point_link(current, control)
    point_link(link, current / "bin/strata")

    env = home / ".config/strata/service.env"
    env.parent.mkdir(parents=True, exist_ok=True)
    try:
        with env.open("x") as stream:
            stream.write('# Bash configuration, read as the service user.\n'
                         'STRATA_PROFILE=\n'
                         'STRATA_EXTRA_ARGS=() # For example: (--parallel 1)\n')
    except FileExistsError:
        pass

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "strata.service"
        source.write_text(unit)
        run(*SUDO, "install", "-o", "root", "-g", "root", "-m", "0644",
            str(source), "/etc/systemd/system/strata.service")
    run(*SUDO, "systemctl", "daemon-reload")
    print(f"Strata installed. Set STRATA_PROFILE in {env}, then run sudo systemctl start strata.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-config", action="store_true", help="read .bench-linux JSON on stdin")
    if parser.parse_args(argv).from_config:
        selected = json.load(sys.stdin).get("local_llm", False)
        if selected is False:
            return
        if selected != "strata":
            parser.error('set local_llm to false or "strata" in .bench-linux')
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.getuid() == 0:
        parser.error("run as a regular user on x86_64 Linux with an AMD RX 9070 XT")
    account = pwd.getpwuid(os.getuid())
    home = Path(account.pw_dir)
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") / "strata"
    setup_strata(account.pw_name, home, data)


if __name__ == "__main__":
    main()
