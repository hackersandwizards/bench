"""Opt-in Arch policy, run through non-interactive sudo by install.sh."""

import grp
import json
import os
import pwd
import re
import shutil
import socket
import subprocess as sp
import sys
import tempfile
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

BACKUP_SCHEDULE = "*-*-* 03:15:00"
SHARE_USER = r"[a-z_][a-z0-9_-]{0,31}"
INTERFACE = r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,14}"


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def nonempty_line(value):
    return isinstance(value, str) and bool(value.strip()) and not re.search(r"[\x00-\x1f\x7f]", value)


def read_settings(source):
    try:
        settings = json.load(source)
    except (ValueError, UnicodeError):
        sys.exit("Invalid JSON in .bench-linux.")
    if not isinstance(settings, dict):
        sys.exit("Set .bench-linux to a JSON object.")
    share = settings.get("media_share")
    if share is not None:
        if not isinstance(share, dict) or not matches(r"[A-Za-z0-9_-]{1,32}", share.get("name")):
            sys.exit("Set media_share.name to a safe SMB share name in .bench-linux.")
        if share["name"].lower() in {"global", "homes", "printers"}:
            sys.exit("Set media_share.name to a non-reserved share name in .bench-linux.")
        path = share.get("path")
        if (not nonempty_line(path) or not path.startswith("/") or ".." in Path(path).parts
                or len(Path(path).parts) < 3 or re.search(r"[%\\]", path)):
            sys.exit("Set media_share.path to an absolute nested directory without traversal in .bench-linux.")
        share["path"] = str(Path("/" + path.lstrip("/")))
        if not matches(SHARE_USER, share.get("user")) or share["user"] == "root":
            sys.exit("Set media_share.user to a safe non-root account in .bench-linux.")
        if "interface" in share and (not matches(INTERFACE, share["interface"]) or share["interface"] == "lo"):
            sys.exit("Set media_share.interface to a non-loopback interface name in .bench-linux.")
    backup = settings.get("backup")
    if backup is not None:
        if not isinstance(backup, dict) or not all(nonempty_line(backup.get(key)) for key in ("repo", "password_file")):
            sys.exit("Set backup.repo and backup.password_file to non-empty strings in .bench-linux.")
        schedule = backup.get("schedule", BACKUP_SCHEDULE)
        if not nonempty_line(schedule) or schedule.endswith("\\"):
            sys.exit("Set backup.schedule to a systemd OnCalendar expression in .bench-linux.")
        excludes = backup.get("excludes", [])
        if not isinstance(excludes, list) or not all(isinstance(item, str) and "\0" not in item for item in excludes):
            sys.exit("Set backup.excludes to a list of strings in .bench-linux.")
    clients = settings.get("remote_clients", [])
    if not isinstance(clients, list) or not all(matches(r"[A-Za-z0-9._-]{1,64}", alias) for alias in clients):
        sys.exit("Set remote_clients to a list of SSH aliases in .bench-linux.")
    return settings


def replace_line(text, pattern, value, path):
    result, count = re.subn(pattern, value, text, flags=re.MULTILINE)
    if count != 1:
        sys.exit(
            f"Expected one {value.split(':')[0]} setting in {path}; check the file."
        )
    return result


def limine_entry(menu, entry):
    """Return the body of a numbered visible Limine leaf, or reject the menu."""
    headers = list(re.finditer(r"^[ \t]*(/+)(\+?)[^\n]*", menu, re.MULTILINE))
    ancestors = []
    visible = []
    for i, header in enumerate(headers):
        depth = len(header[1])
        if depth > len(ancestors) + 1:
            raise ValueError("Check the entry nesting in /boot/limine.conf.")
        ancestors = ancestors[:depth - 1]
        if all(ancestors):
            visible.append(i)
        ancestors.append(bool(header[2]))
    if not 1 <= entry <= len(visible):
        raise ValueError("Choose a visible limine_entry from /boot/limine.conf in .bench-linux.")
    i = visible[entry - 1]
    following = headers[i + 1] if i + 1 < len(headers) else None
    if following and len(following[1]) > len(headers[i][1]):
        raise ValueError("Choose a boot entry, not a directory, in .bench-linux.")
    return menu[headers[i].end():following.start() if following else len(menu)]


def limine(menu, entry):
    try:
        limine_entry(menu, entry)
    except ValueError as error:
        sys.exit(str(error))
    pattern = r"^default_entry:.*$"
    updated = replace_line(
        menu, pattern, f"default_entry: {entry}", "/boot/limine.conf"
    )
    if updated != menu:
        print(f"Limine: previous {re.search(pattern, menu, re.MULTILINE).group()}")
    return updated


SSH = "etc/ssh/sshd_config.d/20-publickey-only.conf"
RTW89 = "etc/modprobe.d/rtw89.conf"
COREDUMP = "etc/systemd/coredump.conf.d/bench.conf"
DOCKER = "etc/docker/daemon.json"
# The name of cachyos-settings' drop-in, which this one replaces.
OOM = "etc/systemd/system/system.slice.d/10-oomd-per-slice-defaults.conf"
SAMBA = "etc/samba/smb.conf"
SMB_IPV6 = ("ufw", "reject", "from", "::/0", "to", "any", "port", "445", "proto", "tcp", "comment", "bench-smb-ipv6")
SMB_IPV6_SHOWN = "ufw reject 445/tcp comment 'bench-smb-ipv6'"
ESPS = "(/boot|/efi|/boot/efi)"
BOOT_CONFIG = f"{ESPS}/limine[.]conf"
BOOT_OVERRIDE = f"{ESPS}/(EFI/limine|boot/limine|boot|limine)/limine[.]conf"
BOOT_IMAGE = (
    f"{ESPS}/[a-f0-9]{{32}}/linux(-[a-zA-Z0-9_-]+)?/"
    "(vmlinuz|initramfs)(-[a-zA-Z0-9_-]+)?([.]img)?"
)


def boot_sudoers(user):
    return (
        f"{user} ALL=(root) NOPASSWD: /usr/bin/cat ^-- {BOOT_CONFIG}$, "
        f"/usr/bin/stat ^-c %f\\:%Y -- ({BOOT_CONFIG}|{BOOT_OVERRIDE}|{BOOT_IMAGE})$, "
        f"/usr/bin/cksum ^-- {BOOT_IMAGE.replace('(vmlinuz|initramfs)', 'vmlinuz')}$, "
        f"/usr/bin/b2sum ^-- {BOOT_IMAGE}$\n"
    )


def files(settings, user, read, *, sysfs=Path("/sys")):
    etc = "etc/systemd"
    timeout = "[Manager]\nDefaultTimeoutStopSec=30s\n"
    result = {
        f"etc/sudoers.d/99-{user}-nopasswd": f"{user} ALL=(ALL:ALL) NOPASSWD: ALL\n" + boot_sudoers(user),
        f"{etc}/journald.conf.d/90-size.conf": "[Journal]\nSystemMaxUse=1G\n",
        COREDUMP: "[Coredump]\nMaxUse=64M\nExternalSizeMax=64M\n",
        OOM: "[Slice]\nManagedOOMSwap=auto\nManagedOOMMemoryPressure=auto\n",
        f"{etc}/system.conf.d/90-timeout.conf": timeout,
        f"{etc}/user.conf.d/90-timeout.conf": timeout
        + "DefaultLimitNOFILE=65536:1048576\n",
        "etc/security/limits.d/90-nofile.conf": f"{user} soft nofile 65536\n{user} hard nofile 1048576\n",
        SSH: (
            "PermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
            "AuthenticationMethods publickey\n"
        ),
    }
    try:
        docker = read(DOCKER)
    except FileNotFoundError:
        docker = "{}"
    try:
        daemon = json.loads(docker)
    except ValueError:
        daemon = None
    if not isinstance(daemon, dict):
        sys.exit("Expected a JSON object in /etc/docker/daemon.json; left it unchanged.")
    if daemon.get("log-driver") != "local":
        daemon["log-driver"] = "local"
        docker = json.dumps(daemon, indent=2) + "\n"
    result[DOCKER] = docker
    pac = "etc/pacman.conf"
    result[pac] = replace_line(
        read(pac), r"^#?[ \t]*CheckSpace[ \t]*$", "CheckSpace", pac
    )
    before = "etc/ufw/before.rules"
    router = IPv4Address(settings["router"])
    group = IPv4Address(socket.INADDR_ALLHOSTS_GROUP)
    marker = "# quiet drop: router IGMP membership queries (no log)\n"
    block = f"{marker}-A ufw-before-input -p igmp -s {router} -d {group} -j DROP\n\n"
    rules = read(before)
    if marker in rules:
        result[before] = replace_line(
            rules,
            re.escape(marker) + r"-A ufw-before-input -p igmp .*\n\n",
            block,
            before,
        )
    else:
        anchor = "# don't delete the 'COMMIT'"
        pattern = rf"^(?={anchor})" if anchor in rules else r"^(?=COMMIT$)"
        result[before] = replace_line(rules, pattern, block, before)

    if settings.get("no_sleep") is True:
        result[f"{etc}/sleep.conf.d/90-no-sleep.conf"] = (
            "[Sleep]\nAllowSuspend=no\nAllowHibernation=no\nAllowHybridSleep=no\nAllowSuspendThenHibernate=no\n"
        )
    if settings.get("wifi_interface"):
        result["etc/NetworkManager/conf.d/90-wifi-powersave-off.conf"] = (
            "[connection]\nwifi.powersave = 2\n"
        )
        if (sysfs / "module/rtw89_pci").is_dir() or any(
            driver.is_dir() for driver in (sysfs / "bus/pci/drivers").glob("rtw89_*")
        ):
            result[RTW89] = (
                "options rtw89_pci disable_aspm_l1=y disable_aspm_l1ss=y disable_clkreq=y\n"
                "options rtw89_core disable_ps_mode=y\n"
            )
    for key in ("zram_max_mib", "limine_entry"):
        value = settings.get(key)
        if value is not None and (type(value) is not int or value < 1):
            sys.exit(f"Set {key} to a positive integer or null in .bench-linux.")
    size = settings.get("zram_max_mib")
    if size:
        result[f"{etc}/zram-generator.conf"] = (
            f"[zram0]\ncompression-algorithm = zstd\nzram-size = min(ram / 2, {size})\n"
            "swap-priority = 100\nfs-type = swap\n"
        )
    entry = settings.get("limine_entry")
    if entry:
        boot = "boot/limine.conf"
        result[boot] = limine(read(boot), entry)
    return result


def run(*args):
    sp.run(args, check=True)


def output(*args):
    return sp.check_output(args, text=True).strip()


def apply_power_profile(settings):
    profile = settings.get("power_profile")
    if profile is None:
        return
    for service in ("org.freedesktop.UPower.PowerProfiles", "net.hadess.PowerProfiles"):
        target = (service, "/" + service.replace(".", "/"), service, "ActiveProfile")
        try:
            active = sp.check_output(
                ("busctl", "get-property", *target), text=True, stderr=sp.PIPE
            ).strip()
        except sp.CalledProcessError:
            continue
        except OSError as error:
            sys.exit(f"Cannot run busctl: {error}. Check systemd or unset power_profile.")
        if not re.fullmatch(r's "[^"]+"', active):
            sys.exit("Unexpected ActiveProfile from busctl. Check power-profiles-daemon.")
        if active != f's "{profile}"':
            try:
                run("busctl", "set-property", *target, "s", profile)
            except (OSError, sp.CalledProcessError):
                sys.exit(f"Cannot set power_profile to {profile}. Check the profiles supported by power-profiles-daemon.")
        return
    sys.exit("Cannot read ActiveProfile. Install or enable power-profiles-daemon, or unset power_profile.")


def private_lan(settings):
    try:
        lan = IPv4Network(settings.get("lan", ""))
    except ValueError:
        lan = None
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if lan is None or lan.prefixlen == 32 or not any(lan.subnet_of(IPv4Network(net)) for net in private):
        sys.exit("Set lan to the RFC1918 IPv4 subnet in CIDR notation in .bench-linux.")
    return lan


# `ufw show added` omits the address family for an unrestricted source and destination.
T3_IPV6_REJECT = "ufw reject 3773/tcp comment 'bench-t3-ipv6'"
TAILSCALE_V4 = IPv4Network("100.64.0.0/10")


def lan_rule(settings):
    return f"ufw allow from {private_lan(settings)} to any port 3773 proto tcp"


def ssh_rules(settings):
    return (
        f"ufw allow from {private_lan(settings)} to any port 22 proto tcp",
        f"ufw allow in on tailscale0 from {TAILSCALE_V4} to any port 22 proto tcp",
        "ufw allow in on tailscale0 from fd7a:115c:a1e0::/48 to any port 22 proto tcp",
    )


def samba_rules(settings):
    return f"ufw allow from {private_lan(settings)} to any port 445 proto tcp", SMB_IPV6_SHOWN


def samba_config(settings):
    share = settings["media_share"]
    iface = share.get("interface")
    if not iface:
        routes = json.loads(output("ip", "-j", "-4", "route", "show", "default"))
        iface = next((route["dev"] for route in routes
                      if matches(INTERFACE, route.get("dev")) and route["dev"] != "lo"), None)
    if not iface:
        sys.exit("No IPv4 default-route interface; set media_share.interface in .bench-linux.")
    return f"""[global]
workgroup = WORKGROUP
server role = standalone server
server min protocol = SMB3_00
server smb encrypt = desired
map to guest = Never
guest account = nobody
bind interfaces only = yes
interfaces = lo {iface}
hosts allow = 127.0.0.1 {private_lan(settings)}
hosts deny = ALL
smb ports = 445
load printers = no
disable spoolss = yes

[{share['name']}]
path = {share['path']}
valid users = {share['user']}
read only = yes
browseable = yes
guest ok = no
"""


def validate_samba(candidate):
    run("testparm", "-s", candidate)


def provision_samba(share, owner, root):
    directory = root / share["path"].lstrip("/")
    if directory.resolve() != directory:
        sys.exit("Refusing to set ownership on a media_share.path with symlink components.")
    if sp.run(("pacman", "-Q", "samba"), check=False, stdout=sp.DEVNULL, stderr=sp.DEVNULL).returncode:
        run("pacman", "-S", "--needed", "--noconfirm", "samba")
    user = share["user"]
    try:
        account = pwd.getpwnam(user)
    except KeyError:
        run("useradd", "--system", "--no-create-home", "--shell", "/usr/bin/nologin", user)
        account = pwd.getpwnam(user)
    try:
        group = grp.getgrnam(user)
    except KeyError:
        run("groupadd", "--system", user)
        group = grp.getgrnam(user)
    if account.pw_gid != group.gr_gid and user not in group.gr_mem:
        run("usermod", "-aG", user, user)
    directory.mkdir(mode=0o750, parents=True, exist_ok=True)
    metadata = directory.stat()
    uid = pwd.getpwnam(owner).pw_uid
    if (metadata.st_uid, metadata.st_gid) != (uid, group.gr_gid):
        os.chown(directory, uid, group.gr_gid)
    if metadata.st_mode & 0o7777 != 0o750:
        directory.chmod(0o750)


def claude_defense(home):
    """Return the Claude Defense profile's physical path, or None where the profile is absent."""
    profile = home / ".claude-defense"
    if not profile.is_symlink() and not profile.exists():
        return None
    script = Path(__file__).resolve().parents[1] / "bin/_claude_defense_dir.sh"
    result = sp.run([script, home], capture_output=True, text=True, check=False)
    if result.returncode:
        sys.exit(result.stderr.strip())
    return Path(result.stdout.removesuffix("\n"))


def install(path, content, mode=None, *, validate=None):
    if path.is_symlink():
        sys.exit(
            f"Refusing to overwrite {path}; replace the symlink with a regular file."
        )
    if path.exists() and path.read_text() == content:
        if mode is not None and path.stat().st_mode & 0o777 != mode:
            path.chmod(mode)
        return False
    sudo = path.parent.name == "sudoers.d"
    if mode is None:
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".tmp", mode="w", delete=False
    ) as tmp:
        tmp.write(content)
    try:
        os.chmod(tmp.name, 0o440 if sudo else mode)
        if sudo:
            run("visudo", "-cf", tmp.name)
        if validate:
            validate(tmp.name)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return True


def install_ssh(path, content):
    previous = path.read_text() if path.exists() else None
    changed = install(path, content)
    try:
        active = output("sshd", "-T").lower().splitlines()
        if (
            "authenticationmethods publickey" in active
            and "pubkeyauthentication yes" in active
            and "passwordauthentication no" in active
            and "kbdinteractiveauthentication no" in active
            and "permitrootlogin no" in active
        ):
            return changed
    except (OSError, sp.CalledProcessError) as error:
        print(error, file=sys.stderr)
    if changed:
        if previous is None:
            path.unlink()
        else:
            install(path, previous)
    sys.exit(
        "SSH validation failed. Kept the previous policy; check sshd_config and earlier drop-ins."
    )


def guard_ssh_client(lan):
    for key in ("SSH_CONNECTION", "SSH_CLIENT"):
        if key not in os.environ:
            continue
        address, *_ = os.environ[key].split() or [""]
        try:
            ip = IPv4Address(address)
        except ValueError:
            ip = None
        if ip is None or (ip not in lan and ip not in TAILSCALE_V4):
            sys.exit(
                f"Refusing to tighten UFW: SSH lockout risk ({key} client is not in {lan} "
                f"or {TAILSCALE_V4}). Re-run from the console or a LAN or Tailscale IPv4 SSH session."
            )


def activate(settings, changed):
    status = output("ufw", "status", "verbose")
    added = output("ufw", "show", "added").splitlines()
    broad_ssh = "ufw allow 22" in added
    deny_incoming = "Default: deny (incoming)" in status
    active = "Status: active" in status
    if broad_ssh or not deny_incoming or not active:
        guard_ssh_client(private_lan(settings))
    for rule in ssh_rules(settings):
        if rule not in added:
            run(*rule.split())
    if settings.get("media_share"):
        allow, reject = samba_rules(settings)
        if allow not in added:
            run(*allow.split())
        if reject not in added:
            run(*SMB_IPV6)
    if broad_ssh:
        run("ufw", "--force", "delete", "allow", "22")
    if not deny_incoming:
        run("ufw", "default", "deny", "incoming")
    if not active:
        run("ufw", "--force", "enable")
    elif "etc/ufw/before.rules" in changed:
        run("ufw", "reload")
    if SSH in changed and not sp.call(["systemctl", "is-active", "--quiet", "sshd"]):
        run("systemctl", "reload", "sshd")
    if OOM in changed:
        run("systemctl", "daemon-reload")
    units = ["sshd", "ufw", "smartd"]
    if settings.get("media_share"):
        units.append("smb.service")
    if output("findmnt", "-n", "-o", "FSTYPE", "/") == "btrfs":
        units.append("btrfs-scrub@-.timer")
    for unit in units:
        enabled = output("systemctl", "show", "-p", "UnitFileState", "--value", unit) == "enabled"
        reload_smb = unit == "smb.service" and SAMBA in changed
        running = (enabled or reload_smb) and not sp.call(["systemctl", "is-active", "--quiet", unit])
        if not enabled:
            run("systemctl", "enable", "--now", unit)
        elif not running:
            run("systemctl", "start", unit)
        if reload_smb and running:
            run("systemctl", "reload-or-restart", unit)
    if (
        settings.get("headless") is True
        and output("systemctl", "get-default") != "multi-user.target"
    ):
        run("systemctl", "set-default", "multi-user.target")
    if settings.get("no_sleep") is True:
        for target in (
            "sleep",
            "suspend",
            "hibernate",
            "hybrid-sleep",
            "suspend-then-hibernate",
        ):
            if Path(f"/etc/systemd/system/{target}.target").resolve() != Path(
                "/dev/null"
            ):
                run("systemctl", "mask", f"{target}.target")


def main(root=Path("/")):
    os.environ["LC_ALL"] = "C"
    settings = read_settings(sys.stdin)
    user = os.environ["SUDO_USER"]
    if (
        settings.get("system") is not True
        or not re.fullmatch("[a-z_][a-z0-9_-]*", user)
        or user == "root"
    ):
        sys.exit(
            "Enable system policy explicitly and run install.sh as a regular user."
        )
    if settings.get("power_profile") not in (None, "performance", "balanced", "power-saver"):
        sys.exit("Set power_profile to performance, balanced, power-saver, or null in .bench-linux.")
    wifi = settings.get("wifi_interface")
    if wifi and wifi not in os.listdir(root / "sys/class/net"):
        sys.exit("Check wifi_interface in .bench-linux against /sys/class/net.")
    online = (root / "run/systemd/system").is_dir()
    if online:
        if "port 22" not in output("sshd", "-T").lower().splitlines():
            sys.exit("System policy requires SSH on port 22. Check sshd_config.")
        allowed = {"ufw allow 22", *ssh_rules(settings)}
        if settings.get("t3_account"):
            allowed.update((lan_rule(settings), T3_IPV6_REJECT))
        if settings.get("media_share"):
            allowed.update(samba_rules(settings))
        for rule in output("ufw", "show", "added").splitlines():
            if rule.startswith("ufw ") and rule not in allowed:
                sys.exit(
                    "Unexpected firewall rule. Review ufw show added before installing."
                )
    paths = files(settings, user, lambda name: (root / name).read_text(), sysfs=root / "sys")
    share = settings.get("media_share")
    if share and online:
        if share.get("interface") and not (root / "sys/class/net" / share["interface"]).exists():
            sys.exit("Check media_share.interface against /sys/class/net.")
        paths[SAMBA] = samba_config(settings)
        provision_samba(share, user, root)
    changed = set()
    for name, content in paths.items():
        path = root / name
        if online and name == SSH:
            written = install_ssh(path, content)
        else:
            if name == COREDUMP:
                directory = path.parent
                if directory.is_symlink():
                    sys.exit(f"Refusing to set permissions on symlink {directory}.")
                directory.mkdir(mode=0o755, parents=True, exist_ok=True)
                if directory.stat().st_mode & 0o777 != 0o755:
                    directory.chmod(0o755)
            validator = validate_samba if name == SAMBA and shutil.which("testparm") else None
            written = install(path, content, mode=0o644 if name in (RTW89, COREDUMP, DOCKER, SAMBA) else None,
                              validate=validator)
        if written:
            changed.add(name)
    if pwd.getpwnam(user).pw_shell != "/usr/bin/zsh":
        run("usermod", "-s", "/usr/bin/zsh", user)
    if online:
        activate(settings, changed)
        apply_power_profile(settings)


if __name__ == "__main__":
    main()
