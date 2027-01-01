# Linux workstations and servers

Bench sets up each Arch or CachyOS host the same way: development toolchains, Docker, the agent runtime and, where enabled, T3 as a background service with its own maintenance schedules. Clone the repository as in the [quick start](../README.md#quick-start), then follow this page top to bottom.

## Install the tools

Run as your regular user, supplying your Git identity:

```bash
./install.sh --git-name "$GIT_AUTHOR_NAME" --git-email "$GIT_AUTHOR_EMAIL"
```

Set those variables first, or omit the arguments if `~/.gitconfig.local` already has `user.name` and `user.email`.

The tools step needs passwordless `sudo` only for `pacman`. If a package is missing, it runs a full system upgrade with the install to avoid a partial Arch upgrade. It links the shared dotfiles and Linux overlay, installs mise tools and the five shared Bun globals from [buns.txt](buns.txt), and uses the official [Claude Code](https://code.claude.com/docs/en/setup), [Antigravity CLI](https://antigravity.google/docs/getting-started/?app=antigravity&tab=cli), [T3 Code](https://t3.codes/docs/install) and [Qonto](https://install.qonto.com/cli) installers. It adds PATH entries to `~/.profile` and `~/.zshenv` and sources bench from `~/.zshrc`.

If no standard SSH identity exists, it makes an Ed25519 key with no passphrase. It registers the public key for each already signed-in `gh` and `glab` account, skipping keys already registered. Re-run after signing in to register any skipped key. Each host keeps its own key: [bench-migrate](migrate.md) copies none.

## Per-host settings: `.bench-linux`

Copy `.bench-linux.example` to `.bench-linux` (ignored by Git) and set only what the host needs. Leave unused settings as shown. Turning a switch off skips it; it doesn't undo an earlier run.

| Key | Effect |
| --- | --- |
| `system` | `true` applies the system policy below; requires full non-interactive sudo |
| `router` | IPv4 address whose IGMP queries are dropped; required with `system` |
| `no_sleep` | blocks suspend |
| `power_profile` | `"performance"`, `"balanced"`, or `"power-saver"` via `power-profiles-daemon`; omit or set `null` to leave unchanged |
| `headless` | boots without a desktop |
| `wifi_interface` | an existing interface; disables Wi-Fi power saving across NetworkManager |
| `zram_max_mib` | caps zram, which defaults to half of RAM, in MiB |
| `limine_entry` | an existing Limine boot entry number |
| `local_llm` | `"strata"` installs [Strata](#local-inference-on-amd-rx-9070-xt) |
| `t3_account`, `lan` | verified T3 email and private IPv4 subnet in CIDR notation; both enable [services](#t3-service) |
| `hub` | URL of your trusted [agent configuration repository](#agent-configuration-hub) |
| `media_share` | `null` by default; with `system`, enables [read-only SMB](#media-share) |
| `backup` | `null` by default; configures [restic backups](#backups) independently of T3 |
| `remote_clients` | `[]` by default; optional SSH aliases, 1–64 letters, digits, dots, underscores or hyphens; a non-empty array opts into `bench-update` from the daily task and `bench-clean` from the weekly task, using the exact SSH invocation in each definition |

### System policy

Test SSH key login on port 22 first. `system: true` keeps sudo passwordless for your user. It disables root SSH login, requires public keys, and limits TCP port 22 to the configured RFC1918 `lan` and Tailscale peers on `tailscale0`. Apply from the console or a tested LAN or Tailscale IPv4 SSH session. Before tightening UFW, the installer refuses SSH clients outside the configured LAN and Tailscale's IPv4 range. It adds the scoped rules before removing the old unrestricted SSH rule. It also drops IGMP queries from `router`, sets zsh as your shell and configures logging, limits, disk checks and monitoring, and takes system services off systemd-oomd's list. Docker's default log driver is set to the rotating `local` driver without replacing other daemon settings. It takes effect after a Docker daemon restart and applies to newly created containers.

### Media share

To serve media on the LAN, set `media_share` to an object such as `{"name":"Media","path":"/srv/media","user":"media"}`. Choose a share name with 1–32 letters, digits, underscores or hyphens and a non-root Unix account name. Use an absolute subdirectory such as `/srv/media`, without `..` or symlink components. Top-level directories are not allowed. Bench owns `/etc/samba/smb.conf` and sets the share directory to mode `0750` with the installing user as owner and the share account's group. The optional `interface` overrides the IPv4 default-route interface.

Set the SMB password locally with `sudo smbpasswd -a media` (substitute the configured account). The share requires SMB3 and authentication, is read-only and allows TCP 445 from `lan` on IPv4 only. Existing files need to be readable by the share account. If you remove the configuration, disable `smb.service` and remove its two UFW rules before reapplying system policy; bench does not undo prior setup.

### Backups

Set `backup.repo` to an initialized restic repository (for example `sftp:backup-host:/backups/bench`) and `backup.password_file` to a private password file outside the backup sources. The file path can be absolute, use `~/`, or be relative to the bench checkout. For SFTP, set up non-interactive SSH authentication before enabling the timer. Optional `backup.schedule` is a systemd OnCalendar expression (default `*-*-* 03:15:00`); `backup.excludes` adds restic patterns.

Run `bench-backup --dry-run` to see the plan without contacting the repository, `bench-backup run` to back up now, `bench-backup status` for the last run, or `bench-backup check` to check a 5% sample without starting a backup. The user timer adds up to 15 minutes of jitter and catches up after downtime. Enable lingering for the account if backups must run while logged out. To stop scheduled backups, disable `bench-backup.timer` with `systemctl --user disable --now bench-backup.timer` and unset `backup`.

Backups include T3 settings, secrets and attachments; `~/dev`, `~/opt`, `~/.claude`, `~/.config/gws`, `~/.mcp-auth`, `~/.ssh`, bench's `secrets.zsh` and Atuin history. Protect access to the repository: it contains credentials. When T3's database exists, restic stores a consistent SQLite copy as `/statev2.sqlite`, not the live file. Development build caches, Strata and media are excluded. Bench keeps 14 daily, 8 weekly and 6 monthly snapshots per host under its backup tag and checks repository metadata after pruning. On Sundays, it also reads a 5% sample of repository data. A partial restic snapshot still gets retention and verification, but its status is `incomplete` and `bench-doctor` warns. The private last-run summary lives at `~/.local/state/bench-backup/last-run.json`.

### T3 service

To enable services, set both `t3_account` and `lan`. Apply T3 service changes from a shell outside T3. This requires passwordless sudo and an active ufw firewall with incoming connections denied by default. It grants root-equivalent Docker access, enables lingering, starts T3 and `cswap auto`, sets up the browser and protects T3 and detected SSH and Tailscale services from memory pressure. It writes `~/.t3/service.env` from [service.env.example](../linux/service.env.example); telemetry and the OpenTelemetry SDK are off by default. The private IPv4 LAN gets TCP port 3773; ufw rejects IPv6 on that port so clients can fall back to IPv4 without waiting on a dropped connection. Check `t3 connect request status` and approve the matching code on a signed-in device. Reboot before checking Docker access from T3.

### Agent configuration hub

After signing in to Git, set `hub`. The installer clones it into `~/.claude`, installs its locked Bun dependencies and Git hooks, then runs its `scripts/sync-agent-config.sh`. That script can commit and push changes. Run with agents idle. The installer grants project trust to bench, the configured hub, and checkouts under `~/dev` and `~/opt` whose Git `origin` belongs to `github.com/hackersandwizards`. Other checkouts need manual trust; the installer does not revoke existing trust. An existing [`~/.claude-defense` profile](commands.md#both-systems) gets the same trust. Run `./install.sh` again after copying repositories.

## Maintenance schedules

The installer checks for `update-bench-daily` and `cleanup-bench-weekly` in T3. It starts a setup
thread for missing tasks using the definitions in `.claude/schedules/`. Setup needs an
authenticated pi provider. New tasks stay disabled until the host owner explicitly enables them in their local T3 instance and verifies the gate. Existing tasks keep their IDs. For migration, change the definition
path and gate in place while the task is idle, preserving its prompt prefix and run history.

Use `linux/bin/bench-schedule-gate <name>` from the bench checkout. Configure local triggers
matching each cron: daily at 04:30 for updates, Sundays only at 07:00 for cleanup. A missed Sunday
waits for the next one; Run now in T3 catches it up by hand and bypasses the gate. The gate checks read-only T3 history for completed and active runs, writes nothing and prints its reason. A gate error allows the run; the trigger
bounds that to one attempt per scheduled day. On Linux, `bench-doctor` reports enabled tasks, missing gate
scripts, completed runs older than eight days, database size and configured backup status.

`update-bench-daily` runs the [update-bench skill](../.claude/skills/update-bench/SKILL.md). It checks Arch news before upgrading packages and restarts the host only when required and no other T3 thread is running. A package-mirror download error stays visible but does not block cleanup or the restart checks if pacman goes on to check package integrity, install packages and exit successfully without other errors. `bench-update` itself leaves system upgrades to the package manager. `just check-boot` follows the default entry in Limine's configuration instead of looking for a flat `/boot/vmlinuz-*` path. It checks the kernel against the installed package image and verifies the entry's initramfs, including any Limine hashes. It exits nonzero if it cannot verify the entry. It does not install packages, change restart state, or reboot.

## Qonto

On headless Linux, the Qonto CLI stores credentials in cleartext: bench exports `QONTO_CLI_STORE_CLEARTEXT=1` in the shell, writes it into `~/.codex/config.toml` under `[shell_environment_policy.set]`, and includes it in `~/.t3/service.env` (plus `environment.d/90-bench.conf`) when T3 services are enabled. Sign in manually with `qonto auth login --manual --no-browser --store-cleartext`; `bench-doctor` checks the login and both runtime files.

## Chrome and the remote browser

Bench installs Google Chrome from a pinned [AUR recipe](https://aur.archlinux.org/packages/google-chrome). Use T3's browser first and open Chrome with `google-chrome-stable` if a site needs it. On an existing bench machine, run `linux/bin/bench-install-chrome` to install just Chrome without touching T3. The command keeps newer versions. Update Chrome through the AUR between pin changes.

`bench-chrome-mcp.mjs`, the bench Chrome DevTools MCP launcher, seeds a temporary profile only when both `CHROME_MCP_SEED_COOKIES` (the source database path) and `CHROME_MCP_SEED_DOMAINS` are set. The Linux service template limits seeding to Google, LinkedIn, Fathom and Slack. Other browser launches and E2E tests are unaffected.

On the workstation, run `bench-remote-browser start --background` to open a separate Chrome profile at `about:blank`. The first run downloads and verifies noVNC; it does not start from the installer or touch T3. On the machine where you want to view it, forward the same loopback port over SSH:

```bash
ssh -N -L 127.0.0.1:6080:127.0.0.1:6080 my-linux-host
```

Open [the viewer](http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale). It listens on loopback only and has no separate password, so use it only on a trusted workstation. You can paste into the workstation; its clipboard isn't sent back. Use `--profile NAME` and `--port PORT` for another session, forwarding that same port at both ends. `status` returns 0 when running and 1 when stopped. `stop` closes the browser and keeps its profile. Pass the same `--profile` to both commands.

## T3 latency

On an existing IPv4-only T3 host, use `sudo ufw reject from ::/0 to any port 3773 proto tcp comment bench-t3-ipv6` to apply just the IPv6 fix. No T3 restart or SSH change is needed. Check `sudo ufw status numbered` for `3773/tcp (v6) REJECT IN` and the existing IPv4 LAN allow. Retest the `.local` URL from the Mac.

For a stable IPv4 address, reserve one for the workstation in your router (on a Fritz!Box: the device entry under **Home Network → Network**, **Always assign this network device the same IPv4 address**). On the Mac, set `HostName` to that reserved IPv4 address in the workstation's existing `Host` block in `~/.ssh/config.local`. Keep the hostname alias, user and keys unchanged. Test a new SSH connection before closing the current one. This overrides SSH resolution only, not the T3 browser URL.

## Batch jobs: `app-benchbatch.slice`

Run heavy builds and tests in the shared batch slice:

```sh
systemd-run --user --scope --slice=app-benchbatch.slice -- bun run check
```

The slice drops CPU weight under contention and caps all wrapped jobs together at 24 logical CPUs' worth of time. It does not change runner settings, cap worker counts or affect unwrapped jobs. Use it for the top-level batch command so its children inherit the limit. To add it on an existing setup without restarting T3, run `stow --dir=linux --target="$HOME" --no-folding --restow home && systemctl --user daemon-reload` from the bench checkout. Once a wrapped job is running, `systemctl --user show app-benchbatch.slice -p CPUWeight -p CPUQuotaPerSecUSec` should show weight 20 and a 24-second CPU budget per second.

## Memory shortage: `app-benchtest.slice`

Start a test run that may be ended when memory runs out in its own scope in this slice:

```sh
systemd-run --user --scope --slice=app-benchtest.slice -- choom -n 1000 -- bun run test
```

systemd-oomd ends only scopes in this slice: one at a time, once memory and swap are both over 90 % full, or once the slice's tasks stood still for memory 40 % of the time over 10 seconds. The swap rule passes over a run that holds less than 5 % of all swap. Agent sessions, T3, the desktop and, with `system`, system services are not candidates. `choom` covers the case oomd misses: the kernel's own killer then takes a test process first. With no test run in the slice, only the kernel's killer is left, which ends the largest process among those with the highest `oom_score_adj`.

CachyOS turns this on for every slice, so bench replaces its `10-oomd-per-slice-defaults.conf` with a file of the same name: for the user through Stow, for `system.slice` through the system policy. On an existing setup, without restarting anything, run `stow --dir=linux --target="$HOME" --no-folding home && systemctl --user daemon-reload` from the bench checkout for the user part; `./install.sh` adds the system part. `oomctl` lists the monitored groups, and `bench-doctor` warns about any besides this slice.

## GitLab runner

Jobs run on GitLab's own runners. For a job whose minutes exceed the group's quota, run `bench-gitlab-runner start <group>` on one machine and tag the job `workstation`. This one runner serves every repository of the group, so no repository gets its own. It needs `glab` signed in as an owner of the group. It takes only tagged jobs on protected branches, without privileged mode or the Docker socket, and starts with Docker. A tagged job waits while the machine is off.

`status` returns 0 when it runs. `stop` removes the container and keeps the registration in `~/.config/bench-gitlab-runner`, which holds the runner's token.

## Local inference on AMD RX 9070 XT

On x86_64 Arch or CachyOS, set `"local_llm": "strata"` in `.bench-linux` to install Strata with the regular setup. It is off by default. To install just Strata, run `linux/bin/bench-install-strata` from the checkout as your regular user. The standalone command needs passwordless sudo for the `render` group and system unit. It leaves T3, the firewall and systemd-oomd alone. Open a new login session before using GPU tools from your shell if the installer added you to `render`.

Bench verifies the Control and HIP engine archives from Strata v0.2.34 (both 0.1.84). Run `strata launch` to prepare Qwen4-35B-A3B (Compact with DFlash2, 262,144 tokens of context), then stop that foreground or interactive server before starting the system service. In `~/.config/strata/service.env`, set `STRATA_PROFILE` to the saved profile name or absolute path to its run-config JSON. New installs set `STRATA_EXTRA_ARGS=(--parallel 1 --offline)` for one slot and no network access at startup. Existing files are left untouched.

The service listens only on `127.0.0.1:8002`. Select `workstation/qwen4-35b-a3b` (text only) in Pi or T3 Code. To reach it from the Mac or use Splash from Linux, open the [on-demand SSH tunnel](setup.md#local-inference-on-macos).

The installer neither starts nor enables the service. Use `sudo systemctl start strata` and `sudo systemctl stop strata` for benchmarks. After changing profiles, use `sudo systemctl restart strata`. Once ready to run it at boot, use `sudo systemctl enable --now strata`. Check startup with `journalctl -u strata -b`.
