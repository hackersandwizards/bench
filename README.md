# bench

Bench sets up an Apple Silicon Mac as a thin **client** and one or more Arch or CachyOS hosts as **workstations or servers**. The operating system determines the role. Both use the same zsh setup, Stow dotfiles, Bun, Node, uv and `bench-*` commands. Intel Macs and Debian are unsupported.

- [macOS](macos/): desktop apps, shell and GNU tools, Claude Code, Codex, pi, Antigravity and `cswap`. Open T3 Code when you need it.
- [Linux](linux/): development toolchains, Docker and the agent runtime. Each host can run T3 as a background service with its own maintenance schedules.

> [!CAUTION]
> **Highly opinionated. Don't install blindly.** The wizard installs CLI packages, apps (Ghostty, browsers, editors, Office, Slack) and Mac App Store apps from the [Brewfile](Brewfile), symlinks `home/` into `$HOME`, appends a line to `~/.zshrc` and links the Ghostty config. Walk through the files, with an AI agent if you like, before you run `install.sh`.

| You want | Go to |
| --- | --- |
| See what gets installed | [Brewfile](Brewfile), [docs/setup.md](docs/setup.md) |
| Set up a new Mac | [Before you start](#before-you-start), then [Install](#install) |
| Set up an Arch or CachyOS machine | [Linux tools](#linux-tools-arch-and-cachyos) |
| Move your checkouts to another machine | [Move to another machine](#move-to-another-machine) |
| Finish what the wizard leaves to you | [docs/setup.md](docs/setup.md#after-the-wizard) |
| Keep a machine current, move a folder, capture a setting | [Daily use](#daily-use) |
| Transcribe a recording with T3 Code's Parakeet Ultra | [docs/transcription.md](docs/transcription.md) |
| Change the terminal colours | [docs/theming.md](docs/theming.md) |
| Change this repository | [Work on it](#work-on-it) |

## Before you start

- Sign in to the App Store to install Moom Classic with `mas`.
- Grant the terminal Full Disk Access (System Settings -> Privacy & Security) before the wizard's Safari-favorites step: it reads `~/Library/Safari/Bookmarks.plist` and can only warn without it.

## Install

```bash
git clone https://github.com/hackersandwizards/bench.git \
  ~/dev/hackersandwizards/internal/bench
cd ~/dev/hackersandwizards/internal/bench
./install.sh
```

`install.sh` selects the installer with `uname`. On a Mac the wizard asks before changing your settings and can be re-run. It ends on `Done` with a recap of any warnings. Open a new terminal, then run `bench-doctor`: it checks that everything is wired up. Then work through [After the wizard](docs/setup.md#after-the-wizard).

`./macos.sh` sets about 60 macOS system defaults and the default apps; the wizard offers it as one of its steps. Its trackpad and keyboard defaults apply after a logout.

The Dock, Finder sidebar and Moom steps replace your own layout with the snapshots in `docs/`. Say no to them to keep yours.

Accept the Stow step before installing mise tools. The Mac wizard uses [macos/Brewfile](macos/Brewfile), the same list as `brew bundle` at the repository root. It skips Docker, OrbStack, development toolchains, Git hosting logins and project clones. It leaves sleep settings and existing apps and schedules alone. Run maintenance on demand.

### Linux tools (Arch and CachyOS)

On each Linux host, clone the repository and change into its directory as above. Then run as your regular user, supplying your Git identity:

```bash
./install.sh --git-name "$GIT_AUTHOR_NAME" --git-email "$GIT_AUTHOR_EMAIL"
```

Set those variables first, or omit the arguments if `~/.gitconfig.local` already has `user.name` and `user.email`.

The tools step needs passwordless `sudo` only for `pacman`. If a package is missing, it runs a full system upgrade with the install to avoid a partial Arch upgrade. It links the shared dotfiles and Linux overlay, installs mise tools and the five shared Bun globals from `docs/buns.txt`, and uses the official [Claude Code](https://code.claude.com/docs/en/setup), [Antigravity CLI](https://antigravity.google/docs/getting-started/?app=antigravity&tab=cli), [T3 Code](https://t3.codes/docs/install) and [Qonto](https://install.qonto.com/cli) installers. It adds PATH entries to `~/.profile` and `~/.zshenv` and sources bench from `~/.zshrc`.

On headless Linux, Qonto stores credentials in cleartext. Sign in with `qonto auth login --manual --no-browser --store-cleartext`.

Bench installs Google Chrome from a pinned [AUR recipe](https://aur.archlinux.org/packages/google-chrome). Use T3's browser first and open Chrome with `google-chrome-stable` if a site needs it. On an existing bench machine, run `linux/bin/bench-install-chrome` to install just Chrome without touching T3. The command keeps newer versions. Update Chrome through the AUR between pin changes.

If no standard SSH identity exists, it makes an Ed25519 key with no passphrase. It registers the public key for each already signed-in `gh` and `glab` account, skipping keys already registered. Re-run after signing in to register any skipped key.

For each host, copy `.bench-linux.example` to `.bench-linux` (ignored by Git). Test SSH key login on port 22 first. Setting `system` to `true` requires full non-interactive sudo and keeps it passwordless for your user. It disables root SSH login, requires public keys, and limits TCP port 22 to the configured RFC1918 `lan` and Tailscale peers on `tailscale0`. Apply from the console or a tested LAN or Tailscale IPv4 SSH session. Before tightening UFW, the installer refuses SSH clients outside the configured LAN and Tailscale's IPv4 range. It adds the scoped rules before removing the old unrestricted SSH rule. It also drops IGMP queries from `router` (required IPv4 address), sets zsh as your shell and configures logging, limits, disk checks and monitoring.

Set `no_sleep` to block suspend or `headless` to boot without a desktop. Set `wifi_interface` to an existing interface to disable Wi-Fi power saving across NetworkManager, `zram_max_mib` to cap half of RAM in MiB, or `limine_entry` to an existing boot entry number. Leave unused settings as shown. Turning a switch off skips it, it doesn't undo an earlier run.

To enable services, set both `t3_account` (verified email) and `lan` (private IPv4 subnet in CIDR notation). Apply T3 service changes from a shell outside T3. This requires passwordless sudo and an active ufw firewall with incoming connections denied by default. It grants root-equivalent Docker access, enables lingering, starts T3 and `cswap auto`, sets up the browser and protects T3 and detected SSH and Tailscale services from memory pressure. The private IPv4 LAN gets TCP port 3773; ufw rejects IPv6 on that port so clients can fall back to IPv4 without waiting on a dropped connection. Check `t3 connect request status` and approve the matching code on a signed-in device. Reboot before checking Docker access from T3.

After signing in to Git, set `hub` to the URL of your trusted agent configuration repository. The installer clones it into `~/.claude`, installs its locked Bun dependencies and Git hooks, then runs its `scripts/sync-agent-config.sh`. That script can commit and push changes. Run with agents idle. The installer grants project trust to bench, the configured hub, and checkouts under `~/dev` and `~/opt` whose Git `origin` belongs to `github.com/hackersandwizards`. Other checkouts need manual trust; the installer does not revoke existing trust. Run `./install.sh` again after copying repositories.

The Linux installer checks the T3 tasks `update-bench-daily` and `cleanup-bench-weekly`. If either is missing, it starts a setup thread in the running T3 environment. This needs an authenticated pi provider and the schedule files and skill from your agent configuration. If setup is unavailable, the installer prints what to check before you re-run it. It leaves disabled tasks untouched.

### Remote browser on Linux

On the workstation, run `bench-remote-browser start --background` to open a separate Chrome profile at `about:blank`. The first run downloads and verifies noVNC; it does not start from the installer or touch T3. On the machine where you want to view it, forward the same loopback port over SSH:

```bash
ssh -N -L 127.0.0.1:6080:127.0.0.1:6080 my-linux-host
```

Open [the viewer](http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale). It listens on loopback only and has no separate password, so use it only on a trusted workstation. You can paste into the workstation; its clipboard isn't sent back. Use `--profile NAME` and `--port PORT` for another session, forwarding that same port at both ends. `status` returns 0 when running and 1 when stopped. `stop` closes the browser and keeps its profile. Pass the same `--profile` to both commands.

### Local inference on AMD RX 9070 XT

On x86_64 Arch or CachyOS, set `"local_llm": "strata"` in `.bench-linux` to install Strata with the regular setup. It is off by default. To install just Strata, run `linux/bin/bench-install-strata` from the checkout as your regular user. The standalone command needs passwordless sudo for the `render` group and system unit. It leaves T3, the firewall and systemd-oomd alone. Open a new login session before using GPU tools from your shell if the installer added you to `render`.

Bench verifies the Control and HIP engine archives from Strata v0.2.34 (both 0.1.84). Run `strata launch` to prepare a model, then stop that foreground or interactive server before starting the system service. Edit `~/.config/strata/service.env` and set `STRATA_PROFILE` to a saved profile name or the absolute path to its run-config JSON. Optional serve flags go in a Bash array, for example `STRATA_EXTRA_ARGS=(--parallel 1)`. The service always binds to `127.0.0.1:8002`.

The installer neither starts nor enables the service. Use `sudo systemctl start strata` and `sudo systemctl stop strata` for benchmarks. After changing profiles, use `sudo systemctl restart strata`. Once ready to run it at boot, use `sudo systemctl enable --now strata`. Check startup with `journalctl -u strata -b`.

### T3 latency and batch jobs on Linux

On an existing IPv4-only T3 host, use `sudo ufw reject from ::/0 to any port 3773 proto tcp comment bench-t3-ipv6` to apply just the IPv6 fix. No T3 restart or SSH change is needed. Check `sudo ufw status numbered` for `3773/tcp (v6) REJECT IN` and the existing IPv4 LAN allow. Retest the `.local` URL from the Mac.

For a stable IPv4 address, open the workstation's device entry under **Home Network → Network** in the Fritz!Box and enable **Always assign this network device the same IPv4 address**. On the Mac, set `HostName` to that reserved IPv4 address in the workstation's existing `Host` block in `~/.ssh/config.local`. Keep the hostname alias, user and keys unchanged. Test a new SSH connection before closing the current one. This overrides SSH resolution only, not the T3 browser URL.

Run heavy builds and tests in the shared batch slice:

```sh
systemd-run --user --scope --slice=app-benchbatch.slice -- bun run check
```

The slice drops CPU weight under contention and caps all wrapped jobs together at 24 logical CPUs' worth of time. It does not change runner settings, cap worker counts or affect unwrapped jobs. Use it for the top-level batch command so its children inherit the limit. To add it on an existing setup without restarting T3, run `stow --dir=linux --target="$HOME" --no-folding --restow home && systemctl --user daemon-reload` from the bench checkout. Once a wrapped job is running, `systemctl --user show app-benchbatch.slice -p CPUWeight -p CPUQuotaPerSecUSec` should show weight 20 and a 24-second CPU budget per second.

## Daily use

- `bench-doctor`: verify the machine setup and see the sign-in command for any missing login. On macOS it checks the client Brewfile and desktop settings. On Linux it also checks T3 maintenance tasks and SSH for GitHub or GitLab remotes under `~/dev`.
- `bench-update` (`ua`) upgrades Homebrew, Antidote, mise tools, global packages and pi extensions. It refreshes both Stow packages before updating mise and skips mise if a conflicting file blocks Stow.
- `bench-clean` (`cleanup`) on macOS clears caches and `.DS_Store` files. It sweeps finished Claude temp entries, per-run leftovers in `$TMPDIR`, Codex images older than 30 days and T3 provider logs older than 14. It deletes a Codex session only when the session and all its descendants are older than 30 days. `--dry-run` previews those sweeps and writes no log.
- `bench-export` is read-only. On macOS it lists installed Homebrew leaves and casks outside the client Brewfile. On Linux it prints the package, mise and Bun inventories.
- On Linux, `bench-update` leaves system upgrades to the package manager. `bench-system-update check-boot` verifies Limine's default kernel and boot images without updating packages or changing restart state. `bench-clean` clears package, mise and Docker builder caches and sweeps owned Playwright, Pi and Node temp entries older than seven days only when neither the entry nor its contents are recent or open. It also sweeps finished Claude temp entries under `~/.cache/claude-code-tmp` (or `CLAUDE_CODE_TMPDIR` or `XDG_CACHE_HOME`) only after seven days without changes. Both temp sweeps need non-interactive sudo for an all-user open-file scan. The Claude sweep also stops if a running Claude process has no matching session record. Use `bench-clean --dry-run` to preview the savings.
- On both systems, `bench-clean` prunes stale Claude and Codex project entries and Claude file-watcher probes older than one day. Use `bench-clean --agent-stores-only` to run just that sweep and add `--dry-run` to preview counts.
- `bench-clean --puppeteer-only` sweeps only the shared Chrome for Testing cache: idle archives older than one day and unpinned builds untouched for seven days. It checks installed Puppeteer revisions in `~/dev` (except `_archive`), `~/opt` and global Bun installs, keeps the newest complete build per browser and platform, and needs an all-user `lsof` scan (non-interactive sudo unless root). Add `--dry-run` to list the candidates.
- `bench-paths <old> [<new>]`: before moving a folder, list every reference to it; `--apply` after the move.
- `bench-prefs-diff snap`, change the setting in System Settings, then `bench-prefs-diff diff`: shows what changed, as `defaults` keys for `macos.sh`.
- `transcribe <file>` writes a transcript and subtitles using T3 Code's Parakeet Ultra model. [Transcription guide](docs/transcription.md)
- `calcopy <ops.json>` corrects iCloud events over CalDAV on either system (Python 3.11+). Export `ICLOUD_CALDAV_USER` and `ICLOUD_CALDAV_PASSWORD` (an app-specific password) in `secrets.zsh`. Run `calcopy ask` for setup help or `calcopy status` to list calendars. Family is excluded.
- `safari-favorites`: export or merge the Safari favorites bar.
- `bench-browser-profile`: create an ephemeral `0700` Chromium `--user-data-dir` (`dir`), a `0600` Playwright `storageState` JSON (`storage-state [--domain ...]`), or run a command with both exported and auto-cleaned on exit (`run -- <cmd>`), seeded from T3's server-browser cookies.
- `ZSH_PROFILE=1 zsh -i -c exit`: profile shell startup.

In a terminal, `bench-update` and `bench-clean` show each step's result and duration, the tail of failed tool output, and the cleanup reports. They print the path to the full step log at the end, one file per command in `.bench-logs/` that its next run overwrites. With redirected stdout, tool output streams as it runs. Set `BENCH_OUTPUT=stream` or `BENCH_OUTPUT=quiet` to choose the mode explicitly. Use stream mode if an installer writes its prompt to stdout or stderr.

On Linux, `update-bench-daily` runs the [update-bench skill](.claude/skills/update-bench/SKILL.md). It checks Arch news before upgrading packages and restarts the host only when required and no other T3 thread is running.

### Move to another machine

`bench-migrate` runs on the machine you move from and copies folders to an SSH alias from `~/.ssh/config`, here `my-linux-host`. Preview first; it writes nothing:

```bash
bench-migrate plan --target my-linux-host --folder '~/dev' '~/dev' default rw
```

For a standing list, write `target my-linux-host` and one tab-separated row per folder into `.bench-migrate` (ignored by Git) and run `bench-migrate plan` without flags. `bench-migrate --help` gives the file format and the steps after `plan`.

`bench-migrate gws --target my-linux-host` transfers the source sign-in over SSH on macOS and Linux. It writes the target credentials privately and keeps the previous file as `.bak`.

`bench-migrate cookies` defaults to local T3 on macOS, with Safari taking priority over Chrome, then T3. On Linux, Chrome takes priority over T3 and the destination must be remote. For any remote profile, name the host, profile and domains explicitly: `bench-migrate cookies --target my-linux-host --only-target remote-t3 --domains example.com --dry-run`. Domains match exact names and subdomains; use `remote-chrome` only to change the target's native Chrome profile. Drop `--dry-run` to write; use `--restart-browser` only if the selected profile is locked.

The bench Chrome DevTools MCP launcher seeds a temporary profile only when both `CHROME_MCP_SEED_COOKIES` (the source database path) and `CHROME_MCP_SEED_DOMAINS` are set. The Linux service template limits seeding to Google, LinkedIn, Fathom and Slack. Other browser launches and E2E tests are unaffected.

## Documentation

- [Setup](docs/setup.md): what each wizard step does, the checklist after it, the AdGuard download workaround.
- [Transcription](docs/transcription.md) covers model setup, subtitle timing and the measurements behind the choice of Parakeet Ultra.
- [Theming](docs/theming.md): Ghostty's palette as the one colour source for the terminal tools.
- [Path stores](docs/path-stores.md): every store that keeps a `~/dev` or `~/opt` path, the list behind `bench-paths`.
- [Bun globals](docs/buns.txt) for both installers and the [Linux checkout checklist](docs/repos.txt) for `bench-doctor`. Copy or clone those projects separately.

## Work on it

- `bench-test`: tests for `bin/_lib.sh`, the `bin/` scripts and repository invariants.
- `.githooks/pre-commit` runs betterleaks, shellcheck and `zsh -n` on staged files. `.githooks/pre-push` runs `bench-test` and Ruff on the repository's Python files. The Mac uses `uvx ruff` if Ruff is not on PATH. The installers set `core.hooksPath` for this repository only.
- There are no releases: a new machine clones `main`.
- Layout, conventions and who maintains the defaults: [CLAUDE.md](CLAUDE.md).

## Licence

Maintained by hackers&wizards GmbH under the [PolyForm Strict License 1.0.0](LICENSE): you may use it for noncommercial purposes, but not distribute it or make changes or new works based on it. The Weather Icons font in `fonts/` is under the SIL Open Font License 1.1.
