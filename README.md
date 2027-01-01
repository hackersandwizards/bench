# bench

Bench turns an Apple Silicon Mac into a thin **client** and one or more Arch or CachyOS hosts into reproducible **workstations or servers**. The operating system selects the role; both share the zsh setup, Stow dotfiles, mise tools and the `bench-*` commands.

- [macOS](macos/): desktop apps, shell and GNU tools, Claude Code, Codex, pi, Antigravity and `cswap`. Open T3 Code when you need it.
- [Linux](linux/): development toolchains, Docker and the agent runtime. Each host can run T3 as a background service with its own maintenance schedules.

> [!CAUTION]
> **Highly opinionated. Don't install blindly.** The wizard installs CLI packages, apps (Ghostty, browsers, editors, Office, Slack) and Mac App Store apps from the [Brewfile](Brewfile), symlinks `home/` into `$HOME`, appends a line to `~/.zshrc` and links the Ghostty config. Walk through the files, with an AI agent if you like, before you run `install.sh`.

| You want | Go to |
| --- | --- |
| See what gets installed | [Brewfile](Brewfile), [docs/setup.md](docs/setup.md) |
| Set up a new Mac | [Quick start](#quick-start) |
| Set up an Arch or CachyOS host | [Linux](#linux), then [docs/linux.md](docs/linux.md) |
| Move or clone your checkouts to an Arch or CachyOS LAN workstation | [docs/migrate.md](docs/migrate.md) |
| Keep a machine current or clean | [Common commands](#common-commands) |
| Read the setup without running it | [docs/setup.md](docs/setup.md), [docs/linux.md](docs/linux.md) |

## Quick start

- Sign in to the App Store to install Moom Classic with `mas`.
- Grant the terminal Full Disk Access (System Settings → Privacy & Security) so the Safari-favorites step can read your bookmarks.

```bash
git clone https://github.com/hackersandwizards/bench.git \
  ~/dev/hackersandwizards/internal/bench
cd ~/dev/hackersandwizards/internal/bench
./install.sh
```

`install.sh` picks the installer with `uname`. On a Mac the wizard asks before each step, can be re-run and ends on `Done` with a recap of any warnings. Open a new terminal, run `bench-doctor`, then work through [After the wizard](docs/setup.md#after-the-wizard).

### Linux

Clone the same way on each host, then run as your regular user:

```bash
./install.sh --git-name "$GIT_AUTHOR_NAME" --git-email "$GIT_AUTHOR_EMAIL"
```

Omit the arguments if `~/.gitconfig.local` already holds `user.name` and `user.email`. Per-host settings (`.bench-linux`), services and schedules: [docs/linux.md](docs/linux.md).

## Common commands

The installers put `bin/` on `PATH`. `just` in the checkout lists the same tasks.

| Task | `just` | Command |
| --- | --- | --- |
| Check setup and missing logins | `just doctor` | `bench-doctor` |
| Upgrade tools, globals and Stow links | `just update` | `bench-update` (`ua`) |
| Preview the cleanup | `just clean` | `bench-clean --dry-run` |
| Clean caches and stale temp files | `just clean-apply` | `bench-clean` (`cleanup`) |
| Report package drift or inventory | `just export` | `bench-export` |
| Preview a move to another machine | `just migrate-plan` | `bench-migrate plan` |
| Verify the Linux boot entry | `just check-boot` | `bench-system-update check-boot` |
| Manage the isolated Linux browser | `just remote-browser <start\|status\|stop>` | `bench-remote-browser` |
| Find every reference before moving a folder | | `bench-paths <old> [<new>]` |
| Transcribe a recording | | `transcribe <file>` |
| Correct iCloud events | | `calcopy <ops.json>` |

What each command touches on macOS and Linux: [docs/commands.md](docs/commands.md).

## Documentation

- [docs/setup.md](docs/setup.md): macOS client setup, the checklist after the wizard and the desktop snapshots.
- [docs/linux.md](docs/linux.md): Arch and CachyOS hosts: `.bench-linux`, services, Qonto, the remote browser, T3 latency, the batch and test slices, local inference and maintenance schedules.
- [docs/migrate.md](docs/migrate.md): move or clone checkouts, selected settings and sign-ins, and cookies from macOS or Linux to an Arch or CachyOS workstation on the LAN.
- [docs/commands.md](docs/commands.md): every `bench-*` command and helper, per system.
- [docs/path-stores.md](docs/path-stores.md): every store that keeps a `~/dev` or `~/opt` path, the list behind `bench-paths`.
- [docs/transcription.md](docs/transcription.md): `transcribe`, its model and subtitle timing.
- [docs/theming.md](docs/theming.md): Ghostty's palette as the one colour source for the terminal tools.
- [Bun globals](docs/buns.txt) for both installers and the [Linux checkout checklist](docs/repos.txt) for `bench-doctor`.

## Work on it

- `just test` runs `bin/bench-test`; `just lint` runs Ruff and shellcheck on the files the Git hooks check.
- `.githooks/pre-commit` runs betterleaks, shellcheck and `zsh -n` on staged files; `.githooks/pre-push` runs `bench-test` and Ruff. The installers set `core.hooksPath` for this repository only.
- There are no releases: a new machine clones `main`. Layout and conventions: [CLAUDE.md](CLAUDE.md).

## Licence

Maintained by hackers&wizards GmbH under the [PolyForm Strict License 1.0.0](LICENSE): you may use it for noncommercial purposes, but not distribute it or make changes or new works based on it. The Weather Icons font in `fonts/` is under the SIL Open Font License 1.1.
