"""Opt-in Arch policy, run through non-interactive sudo by install.sh."""

import json
import os
import pwd
import re
import socket
import subprocess as sp
import sys
import tempfile
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path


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
        f"/usr/bin/cksum ^-- {BOOT_IMAGE.replace('(vmlinuz|initramfs)', 'vmlinuz')}$\n"
    )


def files(settings, user, read, *, sysfs=Path("/sys")):
    etc = "etc/systemd"
    timeout = "[Manager]\nDefaultTimeoutStopSec=30s\n"
    result = {
        f"etc/sudoers.d/99-{user}-nopasswd": f"{user} ALL=(ALL:ALL) NOPASSWD: ALL\n" + boot_sudoers(user),
        f"{etc}/journald.conf.d/90-size.conf": "[Journal]\nSystemMaxUse=1G\n",
        COREDUMP: "[Coredump]\nMaxUse=64M\nExternalSizeMax=64M\n",
        f"{etc}/system.conf.d/90-timeout.conf": timeout,
        f"{etc}/user.conf.d/90-timeout.conf": timeout
        + "DefaultLimitNOFILE=65536:1048576\n",
        "etc/security/limits.d/90-nofile.conf": f"{user} soft nofile 65536\n{user} hard nofile 1048576\n",
        SSH: (
            "PermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
            "AuthenticationMethods publickey\n"
        ),
    }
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


def install(path, content, mode=None):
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
    units = ["sshd", "ufw", "smartd"]
    if output("findmnt", "-n", "-o", "FSTYPE", "/") == "btrfs":
        units.append("btrfs-scrub@-.timer")
    for unit in units:
        if (
            output("systemctl", "show", "-p", "UnitFileState", "--value", unit)
            != "enabled"
        ):
            run("systemctl", "enable", "--now", unit)
        elif sp.call(["systemctl", "is-active", "--quiet", unit]):
            run("systemctl", "start", unit)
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
    settings = json.load(sys.stdin)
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
        for rule in output("ufw", "show", "added").splitlines():
            if rule.startswith("ufw ") and rule not in allowed:
                sys.exit(
                    "Unexpected firewall rule. Review ufw show added before installing."
                )
    paths = files(settings, user, lambda name: (root / name).read_text(), sysfs=root / "sys")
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
            written = install(path, content, mode=0o644 if name in (RTW89, COREDUMP) else None)
        if written:
            changed.add(name)
    if pwd.getpwnam(user).pw_shell != "/usr/bin/zsh":
        run("usermod", "-s", "/usr/bin/zsh", user)
    if online:
        activate(settings, changed)
        apply_power_profile(settings)


if __name__ == "__main__":
    main()
