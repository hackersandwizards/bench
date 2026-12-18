# bench

The machine setup of hackers&wizards, in three parts: the shared core at the root (zsh, Stow dotfiles, mise and the `bench-*` commands that keep a machine current), the install wizard for Apple Silicon Macs in `macos/`, and the installer for Arch and CachyOS in `linux/`. It is our own setup, published as it is, not a general dotfiles framework. Intel Macs and Debian are not supported.

> [!CAUTION]
> **Highly opinionated. Don't install blindly.** The wizard installs CLI packages, apps (Ghostty, browsers, editors, Office, Slack) and Mac App Store apps from the [Brewfile](Brewfile), symlinks `home/` into `$HOME`, appends a line to `~/.zshrc` and links the Ghostty config. Walk through the files, with an AI agent if you like, before you run `install.sh`.

| You want | Go to |
| --- | --- |
| See what gets installed | [Brewfile](Brewfile), [docs/setup.md](docs/setup.md) |
| Set up a new Mac | [Before you start](#before-you-start), then [Install](#install) or [Thin Mac](#thin-mac) |
| Set up an Arch or CachyOS machine | [Linux tools](#linux-tools-arch-and-cachyos) |
| Move your checkouts to another machine | [Move to another machine](#move-to-another-machine) |
| Finish what the wizard leaves to you | [docs/setup.md](docs/setup.md#after-the-wizard) |
| Keep a machine current, move a folder, capture a setting | [Daily use](#daily-use) |
| Transcribe a recording with T3 Code's Parakeet Ultra | [docs/transcription.md](docs/transcription.md) |
| Change the terminal colours | [docs/theming.md](docs/theming.md) |
| Change this repository | [Work on it](#work-on-it) |

## Before you start

- Colleagues at hackers&wizards: set up your company accounts first, as the onboarding in the Company OS handbook lists them.
- Sign into the App Store, else `brew bundle` skips the `mas` apps (Amphetamine and Moom Classic).
- For the full profile, have your GitHub account, and a GitLab account if you use one: the wizard runs `gh auth login` and `glab auth login`.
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

### Thin Mac

For a MacBook that leaves builds and scheduled jobs to a workstation, run `./install.sh --profile thin` instead of `./install.sh`. Accept the Stow step before installing mise tools. The wizard saves the choice in `.bench-profile` in this checkout (ignored by Git). With no file the default is `full`. To switch back, run `./install.sh --profile full` and accept Stow again.

[The thin Brewfile](macos/Brewfile.thin) keeps the desktop apps, fonts, shell tools and Moom Classic. The wizard installs Claude Code, Codex, pi, agy and `cswap`, skips Git hosting logins and default clones, and leaves T3 Code on demand. It doesn't remove existing apps, disable existing schedules or change sleep settings. Use `brew bundle --file=macos/Brewfile.thin` for a manual install: plain `brew bundle` still uses the full list.

Run `bench-update` and `bench-doctor` on demand. On thin Macs, `bench-export` only checks installed leaves and casks against `macos/Brewfile.thin`. It never writes shared snapshots in `docs/` or copies files back into `home/`.

### Linux tools (Arch and CachyOS)

Clone as above, then run as your regular user:

```bash
./install.sh --git-name 'Your Name' --git-email 'you@example.com'
```

Omit the arguments if `~/.gitconfig.local` already has `user.name` and `user.email`.

The tools step needs passwordless `sudo` only for `pacman`. If a package is missing, it runs a full system upgrade with the install to avoid a partial Arch upgrade. It links the shared dotfiles and Linux overlay, installs mise tools and selected Bun globals from `docs/buns.txt`, and uses the official [Claude Code](https://code.claude.com/docs/en/setup), [Antigravity CLI](https://antigravity.google/docs/getting-started/?app=antigravity&tab=cli) and [T3 Code](https://t3.codes/docs/install) installers. It adds PATH entries to `~/.profile` and `~/.zshenv` and sources bench from `~/.zshrc`.

Bench installs Google Chrome from a pinned [AUR recipe](https://aur.archlinux.org/packages/google-chrome). Use T3's browser first and open Chrome with `google-chrome-stable` if a site needs it. On an existing bench machine, run `linux/bin/bench-install-chrome` to install just Chrome without touching T3. The command keeps newer versions. Update Chrome through the AUR between pin changes.

If no standard SSH identity exists, it makes an Ed25519 key with no passphrase. It registers the public key for each already signed-in `gh` and `glab` account, skipping keys already registered. Re-run after signing in to register any skipped key.

For a dedicated Linux machine, copy `.bench-linux.example` to `.bench-linux` (ignored by Git). Test SSH key login on port 22 first. Setting `system` to `true` requires full non-interactive sudo and keeps it passwordless for your user. It disables root SSH login, requires public keys, and limits TCP port 22 to the configured RFC1918 `lan` and Tailscale peers on `tailscale0`. Apply from the console or a tested private IPv4/Tailscale session: the installer removes the old unrestricted SSH rule after adding the scoped rules. It also drops IGMP queries from `router` (required IPv4 address), sets zsh as your shell and configures logging, limits, disk checks and monitoring.

Set `no_sleep` to block suspend or `headless` to boot without a desktop. Set `wifi_interface` to an existing interface to disable Wi-Fi power saving across NetworkManager, `zram_max_mib` to cap half of RAM in MiB, or `limine_entry` to an existing boot entry number. Leave unused settings as shown. Turning a switch off skips it, it doesn't undo an earlier run.

To enable services, set both `t3_account` (verified email) and `lan` (private IPv4 subnet in CIDR notation). Apply T3 service changes from a shell outside T3. This requires passwordless sudo and an active ufw firewall with incoming connections denied by default. It grants root-equivalent Docker access, enables lingering, starts T3 and `cswap auto`, sets up the browser and protects T3 and detected SSH and Tailscale services from memory pressure. The private IPv4 LAN gets TCP port 3773; ufw rejects IPv6 on that port so clients can fall back to IPv4 without waiting on a dropped connection. Check `t3 connect request status` and approve the matching code on a signed-in device. Reboot before checking Docker access from T3.

After signing in to Git, set `hub` to the URL of your trusted agent configuration repository. The installer clones it into `~/.claude`, installs its locked Bun dependencies and Git hooks, then runs its `scripts/sync-agent-config.sh`. That script can commit and push changes. Run with agents idle. Only enable this if you trust every checkout under `~/dev` and `~/opt`: the installer grants project trust to those checkouts, bench and the hub. Run `./install.sh` again after copying repositories.

On Linux and full Macs the final install step checks T3 maintenance schedules. If either task is missing, it starts a setup thread in the running T3 Code environment. That requires the bench project, an authenticated Claude provider, and the schedule files and skill from your agent configuration. If setup is unavailable, the installer prints what to check before you re-run it. It leaves disabled tasks untouched.

### T3 latency and batch jobs on Linux

On an existing IPv4-only T3 host, use `sudo ufw reject from ::/0 to any port 3773 proto tcp comment bench-t3-ipv6` to apply just the IPv6 fix. No T3 restart or SSH change is needed. Check `sudo ufw status numbered` for `3773/tcp (v6) REJECT IN` and the existing IPv4 LAN allow. Retest the `.local` URL from the Mac.

For a stable IPv4 address, open the workstation's device entry under **Home Network → Network** in the Fritz!Box and enable **Always assign this network device the same IPv4 address**. On the Mac, set `HostName` to that reserved IPv4 address in the workstation's existing `Host` block in `~/.ssh/config.local`. Keep the hostname alias, user and keys unchanged. Test a new SSH connection before closing the current one. This overrides SSH resolution only, not the T3 browser URL.

Run heavy builds and tests in the shared batch slice:

```sh
systemd-run --user --scope --slice=app-benchbatch.slice -- bun run check
```

The slice drops CPU weight under contention and caps all wrapped jobs together at 24 logical CPUs' worth of time. It does not change runner settings, cap worker counts or affect unwrapped jobs. Use it for the top-level batch command so its children inherit the limit. To add it on an existing setup without restarting T3, run `stow --dir=linux --target="$HOME" --no-folding --restow home && systemctl --user daemon-reload` from the bench checkout. Once a wrapped job is running, `systemctl --user show app-benchbatch.slice -p CPUWeight -p CPUQuotaPerSecUSec` should show weight 20 and a 24-second CPU budget per second.

## Daily use

- `bench-doctor`: verify the machine setup and see the sign-in command for any missing login. On full Macs and Linux it also checks T3 maintenance tasks and SSH for GitHub or GitLab remotes under `~/dev`.
- `bench-update` (`ua`) upgrades Homebrew, Antidote, mise tools, global packages and pi extensions. It refreshes both Stow packages before updating mise and skips mise if a conflicting file blocks Stow.
- `bench-clean` (`cleanup`) on macOS clears caches and `.DS_Store` files. It sweeps finished Claude temp entries, per-run leftovers in `$TMPDIR`, Codex images older than 30 days and T3 provider logs older than 14. It deletes a Codex session only when the session and all its descendants are older than 30 days. `--dry-run` previews those sweeps and writes no log.
- `bench-export`: on a full Mac, check the Brewfile, update `docs/` snapshots and sync `home/` from `$HOME`. On a thin Mac, check the thin Brewfile only. On Linux, print the package, mise and Bun inventories without writing snapshots.
- On Linux, `bench-update` leaves system upgrades to the package manager. `bench-system-update check-boot` verifies Limine's default kernel and boot images without updating packages or changing restart state. `bench-clean` clears package, mise and Docker builder caches and sweeps owned Playwright, Pi and Node temp entries older than seven days only when neither the entry nor its contents are recent or open. It also sweeps finished Claude temp entries under `~/.cache/claude-code-tmp` (or `CLAUDE_CODE_TMPDIR` or `XDG_CACHE_HOME`) only after seven days without changes. Both temp sweeps need non-interactive sudo for an all-user open-file scan. The Claude sweep also stops if a running Claude process has no matching session record. Use `bench-clean --dry-run` to preview the savings.
- On both systems, `bench-clean` prunes stale Claude and Codex project entries and Claude file-watcher probes older than one day. Use `bench-clean --agent-stores-only` to run just that sweep and add `--dry-run` to preview counts.
- `bench-clean --puppeteer-only` sweeps only the shared Chrome for Testing cache: idle archives older than one day and unpinned builds untouched for seven days. It checks installed Puppeteer revisions in `~/dev` (except `_archive`), `~/opt` and global Bun installs, keeps the newest complete build per browser and platform, and needs an all-user `lsof` scan (non-interactive sudo unless root). Add `--dry-run` to list the candidates.
- `bench-paths <old> [<new>]`: before moving a folder, list every reference to it; `--apply` after the move.
- `bench-prefs-diff snap`, change the setting in System Settings, then `bench-prefs-diff diff`: shows what changed, as `defaults` keys for `macos.sh`.
- `transcribe <file>` writes a transcript and subtitles using T3 Code's Parakeet Ultra model. [Transcription guide](docs/transcription.md)
- `calcopy <ops.json>` applies iCloud calendar corrections. Run `calcopy ask` for full calendar access and `calcopy status` to check it.
- `safari-favorites`: export or merge the Safari favorites bar.
- `bench-browser-profile`: create an ephemeral `0700` Chromium `--user-data-dir` (`dir`), a `0600` Playwright `storageState` JSON (`storage-state [--domain ...]`), or run a command with both exported and auto-cleaned on exit (`run -- <cmd>`), seeded from T3's server-browser cookies.
- `ZSH_PROFILE=1 zsh -i -c exit`: profile shell startup.

In a terminal, `bench-update` and `bench-clean` show each step's result and duration, the tail of failed tool output, and the cleanup reports. They print the path to the full step log at the end, one file per command in `.bench-logs/` that its next run overwrites. With redirected stdout, tool output streams as it runs. Set `BENCH_OUTPUT=stream` or `BENCH_OUTPUT=quiet` to choose the mode explicitly. Use stream mode if an installer writes its prompt to stdout or stderr.

The `update-bench` skill (`.claude/skills/update-bench/`) runs the daily loop of these commands and commits the refreshed snapshots. The `update-bench-daily` scheduled task fires it at 05:30, which is why `docs/` changes most days. On Linux the skill also runs `sudo pacman -Syu` and restarts the machine when the update needs it and no other T3 thread is running.

### Move to another machine

`bench-migrate` runs on the machine you move from and copies folders to an SSH alias from `~/.ssh/config`, here `my-linux-host`. Preview first; it writes nothing:

```bash
bench-migrate plan --target my-linux-host --folder '~/dev' '~/dev' default rw
```

For a standing list, write `target my-linux-host` and one tab-separated row per folder into `.bench-migrate` (ignored by Git) and run `bench-migrate plan` without flags. `bench-migrate --help` gives the file format and the steps after `plan`.

`bench-migrate cookies` merges non-expired cookies from Mac Safari, Chrome and T3 (in that priority order) into local T3 only. For a remote profile, name the host, profile and domains explicitly: `bench-migrate cookies --target my-linux-host --only-target remote-t3 --domains google.com,slack.com --dry-run`. Domains match exact names and subdomains; use `remote-chrome` only when you intend to change the native Chrome profile. Drop `--dry-run` to write; use `--restart-browser` only if the selected profile is locked.

The bench Chrome DevTools MCP launcher seeds a temporary profile only when both `CHROME_MCP_SEED_COOKIES` (the source database path) and `CHROME_MCP_SEED_DOMAINS` are set. The Linux service template limits seeding to Google, LinkedIn, Fathom and Slack. Other browser launches and E2E tests are unaffected.

## Documentation

- [Setup](docs/setup.md): what each wizard step does, the checklist after it, the AdGuard download workaround.
- [Transcription](docs/transcription.md) covers model setup, subtitle timing and the measurements behind the choice of Parakeet Ultra.
- [Theming](docs/theming.md): Ghostty's palette as the one colour source for the terminal tools.
- [Path stores](docs/path-stores.md): every store that keeps a `~/dev` or `~/opt` path, the list behind `bench-paths`.
- The `.txt` files in `docs/`: package and machine-state snapshots that `install.sh` replays, except the Homebrew lists (`brews.txt`, `brew-leaves.txt`, `brew-taps.txt`): they record what is installed, and `install.sh` installs from the [Brewfile](Brewfile).

## Work on it

- `bench-test`: tests for `bin/_lib.sh`, the `bin/` scripts and repository invariants.
- `.githooks/pre-commit` runs betterleaks, shellcheck and `zsh -n` on staged files. `.githooks/pre-push` runs `bench-test` and Ruff on the repository's Python files. The installers set `core.hooksPath` for this repository only.
- There are no releases: a new machine clones `main`.
- Layout, conventions and who maintains the defaults: [CLAUDE.md](CLAUDE.md).

## Licence

Maintained by hackers&wizards GmbH under the [PolyForm Strict License 1.0.0](LICENSE): you may use it for noncommercial purposes, but not distribute it or make changes or new works based on it. The Weather Icons font in `fonts/` is under the SIL Open Font License 1.1.
