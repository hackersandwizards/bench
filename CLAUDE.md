# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Purpose

Machine setup in three parts: the shared core at the root (zsh, Stow dotfiles, mise, hooks, the `bench-*` commands), `macos/` for Apple Silicon Macs and `linux/` for Arch and CachyOS. `install.sh` picks the platform part; README describes what each does.

## Structure

```
init.zsh              # Main entry point, self-discovers $ZSH_SETTINGS_DIR
exports.zsh           # PATH, env vars (sources secrets.zsh if present)
aliases.zsh           # Shell aliases
functions.zsh         # Shell functions (fkill, cdf, gs, gshow, v, fview, diff, claude)
fzf.zsh               # fzf defaults + preview command env vars
plugins.txt           # Antidote main plugins (plugins.zsh generated, gitignored)
plugins-post.txt      # Antidote post-compinit plugins (fzf-tab)
starship.toml         # Starship prompt config
ripgreprc             # rg defaults, wired via RIPGREP_CONFIG_PATH in exports.zsh
secrets.zsh           # Untracked, gitignored - API keys go here
install.sh            # Selects macos/install.sh or linux/install.sh by uname
bin/                  # Shared _lib.sh, bench-doctor, bench-update/export/paths/clean/test
                      # bench-migrate runs _migrate.py and _cookies.py on the destination
                      # bench-browser-profile seeds ephemeral Chromium profiles and Playwright storageState
                      # _clean_agent_stores.py and test_agent_stores.py cover stale agent project stores
                      # Mac commands: bench-prefs-diff, safari-favorites, transcribe and calcopy
macos/                # Mac wizard, Brewfile, macos.sh, lib.sh, doctor.sh, env.sh, exports.zsh, init.zsh, fzf.vim
macos/home/           # Full Mac Stow overlay: .gitconfig.platform uses absolute tool paths for launchd
.bench-profile        # Untracked Mac choice: full (default) or thin
macos/Brewfile.thin   # Thin Mac packages, checked by bench-export and bench-doctor
macos/thin/home/.gitconfig.platform  # Git alias without gh/glab helpers
macos/thin/home/.config/mise/config.toml  # Replaces the shared mise config
macos/thin/home/.config/mise/conf.d/platform-tools.toml  # cswap and yt-dlp
macos/calcopy/        # Swift EventKit helper; the signed bundle stays in .calcopy/
macos.sh, Brewfile    # Root entry points for ./macos.sh and brew bundle
linux/                # env.sh locates the Antidote clone; install.sh sets up tools via pacman, then runs the
                      # three steps below when .bench-linux exists; packages-arch.txt (packages-debian.txt unused)
linux/system.py       # Opt-in Arch policy from .bench-linux (SSH, ufw, boot, power, logging), run as root
linux/services.py     # T3 and cswap user services, T3 Connect, LAN rule; writes ~/.t3/service.env from service.env.example
                      # and its runtime cache variables into ~/.codex/config.toml
linux/hub.py          # Clones the agent configuration hub into ~/.claude, syncs it, grants checkout trust
linux/test_install.py # Python tests for the three steps above, run by bench-test
linux/service.env.example  # T3 runtime and filtered Chrome DevTools cookie settings
linux/t3-settings.json, linux/t3-keybindings.json  # Shared T3 preferences applied by services.py
linux/agy-path.sed    # Drops the vendor installer's redundant PATH entries
linux/bin/bench-install-chrome # Installs and verifies the native Chrome package
linux/bin/bench-system-update  # Arch news gate, pacman -Syu and restart decision for update-bench
.bench-linux.example  # Template for .bench-linux (untracked, per machine); keys in README
.bench-migrate        # Untracked bench-migrate config: target host and tab-separated folder rows
linux/home/           # Linux Stow overlay: .gitconfig.platform finds gh, glab, fd and zsh on PATH
assets/               # Desktop wallpapers copied from the brand repository; origin and version in assets/SOURCE.txt
fonts/                # Only fonts with verified redistribution rights (repo is public); free families come as Brewfile font casks
.githooks/pre-commit  # betterleaks + shellcheck + zsh -n on staged files
.githooks/pre-push    # bench-test and Ruff on tracked Python files
.claude/              # Statusline command + Claude Code rules, skills and settings
.codex/               # Codex CLI config
ghostty/              # Ghostty terminal config
home/                 # Dotfile templates symlinked via Stow; .config/mise/ holds the mise config
docs/                 # Package + machine-state snapshots, replayed by install.sh (offline-readable), except the Homebrew lists brews.txt, brew-leaves.txt and brew-taps.txt, which record what is installed (install.sh installs from the Brewfile); setup.md, theming.md and transcription.md are hand-written guides the README links; secret-keys.txt (expected key names) is hand-maintained, never dumped by bench-export; fonts.txt (restore checklist) is a union bench-export only adds to, pruned by hand; path-stores.md (every store keeping a ~/dev or ~/opt path, the list behind bench-paths) is hand-maintained; repos.txt (default clones) is hand-maintained in its selection, with bench-export repointing an entry whose clone moved or was renamed
```

## Conventions

- Modern CLI tools: `eza` (ls), `bat` (cat), `fd` (find), `rg` (grep), `xh` (curl)
- Internal paths use `$ZSH_SETTINGS_DIR` (set by `init.zsh` self-discovery, no hardcoded install location)
- Global npm/bun packages preferred over system installs
- Shared global mise tools live in `home/.config/mise/config.toml`; platform additions live in each Stow overlay's `.config/mise/conf.d/`. Use project configs for Java, Go, and Rust. Homebrew supplies Python where a kept formula depends on it.
- Thin Macs use `macos/thin/home/` instead of `macos/home/` and skip the shared mise config. Keep `bench-export` read-only there. `bin/bench-test` checks the overlay, package lists and snapshot boundary.
- When editing the live Mac's Stow packages, restow `home/` and `macos/home/`, then verify the GitHub helper's origin with `git config --show-origin --get-all credential.https://github.com.helper`, the loaded files with `mise config ls`, and the CLI with `cd ~ && yt-dlp --version`. A fixture alone does not check the live links.
- Keep Apple Silicon Homebrew paths in `macos/` and Mac snapshots in `docs/` (review). Intel Macs are not supported.

## Defaults ownership

Benedikt maintains the defaults: he runs `bench-export` on his machine and commits the refreshed `docs/` snapshots. He curates the `macos.sh` keys and the Stow configs by hand. Everyone else consumes them: `install.sh` replays Dock, sidebar, Moom, and `macos.sh` on a fresh machine. Local deviations on other machines are unsupported: they never reach the snapshots, and accepting the Dock, sidebar or Moom step of `install.sh` resets them. To capture a new System Settings deviation as `defaults` keys for `macos.sh`: `bench-prefs-diff snap`, flip the setting in the UI, `bench-prefs-diff diff`.

## Behavioral rules

Project rules live in `.claude/rules/*.md` (relative to this file). Files with no YAML frontmatter are always-on: read and apply them this session. Files with a `paths:` frontmatter list apply only when editing files matching those globs. Claude loads these natively and excludes the global `~/.claude/rules` here via `claudeMdExcludes`. Codex and pi must read `.claude/rules/` themselves and ignore the global set. These project rules supersede it.
