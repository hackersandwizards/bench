# Setup

The Mac is the client. Builds, Docker, the T3 service and scheduled maintenance run on one or more Linux workstations or servers. See the [install commands](../README.md#quick-start) and [per-host Linux settings](linux.md).

## Before you start

- Grant the terminal Full Disk Access (System Settings -> Privacy & Security) before the wizard's Safari-favorites step: it reads `~/Library/Safari/Bookmarks.plist` and can only warn without it.

## What the wizard does

The wizard finds its own folder. It offers these steps:

- **Packages**: desktop apps, fonts, shell and GNU tools from [macos/Brewfile](../macos/Brewfile). The wizard trusts the listed taps before offering `brew bundle`.
- **Config**: Stow symlinks, Git identity, repository hooks, shell startup, Ghostty, fonts, atuin history import, Homebrew zsh as login shell and Touch ID for sudo.
- **Agents**: Claude Code and Antigravity via their installers, Codex and pi via Bun. The wizard configures Claude Code in T3. T3 runs on demand: its `com.t3tools.t3code.service.plist` LaunchAgent sets both `RunAtLoad` and `KeepAlive` to `false`. The wizard does not add maintenance tasks or change sleep settings.
- **Keys**: the wizard creates a private `secrets.zsh` (mode 600) and prompts for missing names from `docs/secret-keys.txt`. It doesn't sign in to Git hosting services or clone projects.
- **Desktop**: merge Safari favorites, replace the Dock layout, mirror the Finder sidebar (installs mysides via sudo from a GitHub package) and import Moom settings from `docs/`.

The wizard can set Pi web searches to run without the Curator. It creates a private `~/.pi/agent/web-search.json` and leaves existing files alone. The extension can store credentials in that file, so bench does not symlink or export it. If you already have a Pi web search config, run `/curator off` at the Pi prompt to change it.

`./macos.sh` sets about 60 macOS system defaults and the default apps; the wizard offers it as one of its steps. Zed opens txt/md/json/yaml/toml, Ghostty runs .sh/.command/.tool. Its trackpad and keyboard defaults apply after a logout.

The Dock, Finder sidebar and Moom steps replace your own layout with the snapshots in `docs/`. Say no to them to keep yours.

The Mac wizard uses [macos/Brewfile](../macos/Brewfile), the same list as `brew bundle` at the repository root. It skips Docker, OrbStack, development toolchains, Git hosting logins and project clones. It leaves sleep settings and existing apps and schedules alone. Run maintenance on demand.

static.adguard.com drops TLS handshakes on some routes, so the adguard cask download hangs. The wizard's `brew bundle` step works around it and pre-seeds brew's cache from AdGuard's adtidy.org mirror. A manual `brew bundle` run skips that workaround.

Accept Stow before installing mise tools. Both installers link `home/` and their own overlay, `macos/home/` or `linux/home/`. The shared mise config supplies Bun, Node and uv. The Mac adds `cswap` with menu bar support, `yt-dlp` and temporarily `mtplx` for local model evaluation. Linux adds its development tools, including Ruby, npm, Ruff and Scrapling. Both install pi, Codex, `gws`, `chrome-devtools-mcp` and `mcp-remote` from [docs/buns.txt](buns.txt).

On an existing machine, `bench-update` refreshes those links before updating mise. If Stow reports a conflict, move the named file aside and rerun `bench-update`.

## Claude Code temp directory

Bench exports `CLAUDE_CODE_TMPDIR` to `$HOME/Library/Caches/claude-code-tmp` on macOS and to `${XDG_CACHE_HOME:-$HOME/.cache}/claude-code-tmp` on Linux. Create the directory with `mkdir -p "$CLAUDE_CODE_TMPDIR"` from a new bench shell.

The Linux T3 service does not read `exports.zsh`. With services enabled in `.bench-linux`, the Linux `install.sh` writes this value. Otherwise run `printenv CLAUDE_CODE_TMPDIR` and set `CLAUDE_CODE_TMPDIR=<absolute path>` in `~/.t3/service.env` to that value before starting the service. Write the full path, not a variable reference. Do not set a second value in Claude Code's `settings.json`: it overrides the process environment.

## After the wizard

`install.sh` replays everything scriptable. These need a human: interactive logins and UI state macOS exposes no API for. Work through them once after the wizard:

- [ ] **Agent logins**: run `bench-doctor` and follow its sign-in instructions.
- [ ] **Commercial fonts**: the wizard lists fonts from `docs/fonts.txt` that `fonts/` doesn't ship (no redistribution rights, the repo is public). Restore them from a `~/Library/Fonts` backup. Never commit them.
- [ ] **Account switching**: run `cswap` when you need to switch Claude accounts.
- [ ] **Apps without a cask**: Reachy Mini Control from Pollen Robotics; oMLX from its [GitHub release DMG](https://github.com/jundot/omlx/releases), whose app ships the custom Metal kernels the Homebrew formula builds only with full Xcode; the Safari web apps Calendar, Chat and Toggl Track via Safari -> File -> Add to Dock.
- [ ] **Widgets**: rebuild desktop + Notification Center widgets by hand (right-click desktop -> Edit Widgets). macOS has no supported export.
- [ ] **Default-app cleanup**: Apple system apps live in `/System/Applications` and are SIP-protected, so they cannot be deleted. The Dock replay already hides the unwanted ones. Delete unwanted App Store installs from `/Applications`.
- [ ] **App settings outside this repo**: GUI app preferences other than Moom's are not synced. Licensed apps restore their own settings after sign-in.
- [ ] **Dock / sidebar drift**: `bench-doctor` compares the layout with the snapshots. Re-run the wizard to restore them. `bench-export` only checks Homebrew packages.
- [ ] **Log out / restart**: the `macos.sh` trackpad and keyboard defaults only fully apply after a logout.
