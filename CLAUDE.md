# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Purpose

The OS selects the role: `macos/` is the Apple Silicon client, `linux/` a reproducible workstation or server on each of one or more Arch or CachyOS hosts. The root holds zsh, Stow dotfiles, mise, hooks and the shared `bench-*` commands.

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
justfile              # `just` recipes: thin wrappers around bin/ and linux/bin/ (test, lint, doctor, update, clean, ...)
bin/                  # Shared _lib.sh, bench-doctor, bench-update/export/paths/clean/test
                      # Python tools are Python 3.11+ standard library only; transcribe is a uv script
                      # bench-migrate runs _migrate.py and _cookies.py on the destination (macOS or Linux source)
                      # bench-browser-profile seeds ephemeral Chromium profiles and Playwright storageState
                      # bench-chrome-mcp.mjs launches the Chrome DevTools MCP with an optional cookie seed
                      # _clean_agent_stores.py and test_agent_stores.py cover stale agent project stores
                      # _pi_extensions.py and test_pi_extensions.py provision and retire targeted Pi npm overrides
                      # calcopy corrects iCloud events over CalDAV (test_calcopy.py)
                      # claude-defense runs Claude Code on ~/.claude-defense, which bench-claude-defense sets up;
                      # _claude_defense_dir.sh owns its path and refuses links that would share private state;
                      # t3-claude-provider.jaq adds both Claude profiles to T3's settings
                      # test_migrate_linux.py covers Linux-to-Linux migration
                      # Mac commands: bench-prefs-diff, safari-favorites and transcribe
macos/                # Client wizard, Brewfile, macos.sh, lib.sh, doctor.sh, env.sh, exports.zsh, init.zsh, fzf.vim
macos/home/           # Client Stow overlay: Git alias and mise additions (yt-dlp)
macos.sh, Brewfile    # Root entry points for ./macos.sh and brew bundle
linux/                # Workstation/server: install.sh sets up tools via pacman, then runs the
                      # steps below when .bench-linux exists; packages-arch.txt
linux/system.py       # Opt-in Arch policy from .bench-linux (SSH, ufw, boot, power, logging), run as root
linux/services.py     # T3 and cswap user services, T3 Connect, LAN rule; writes ~/.t3/service.env from service.env.example
                      # and its runtime settings into ~/.codex/config.toml
linux/hub.py          # Clones the agent configuration hub into ~/.claude, syncs it, grants checkout trust
linux/strata.py       # Opt-in Strata CLI and RX 9070 XT engine (local_llm in .bench-linux)
linux/test_install.py, linux/test_remote_browser.py  # Python tests for the steps above and the remote browser, run by bench-test
linux/service.env.example  # T3 runtime, Qonto and filtered Chrome DevTools cookie settings
linux/t3-settings.json, linux/t3-keybindings.json  # Shared T3 preferences applied by services.py
linux/agy-path.sed    # Drops the vendor installer's redundant PATH entries
linux/bin/bench-gitlab-runner # One GitLab runner for a group's jobs tagged `workstation` (start, status, stop)
linux/bin/bench-install-chrome # Installs and verifies the native Chrome package
linux/bin/bench-install-strata # Installs just Strata
linux/bin/bench-remote-browser # Isolated Chrome over a loopback-only noVNC viewer (start, status, stop)
linux/bin/bench-system-update  # Arch news gate, pacman -Syu and restart decision for update-bench; check-boot
.bench-linux.example  # Template for .bench-linux (untracked, per machine); keys in docs/linux.md
.bench-migrate        # Untracked bench-migrate config: target host and tab-separated folder rows
linux/home/           # Workstation Stow overlay: Git helpers, mise development tools, systemd batch and test slices
assets/               # Desktop wallpapers copied from the brand repository; origin and version in assets/SOURCE.txt
fonts/                # Only fonts with verified redistribution rights (repo is public); free families come as Brewfile font casks
.githooks/pre-commit  # betterleaks + shellcheck + zsh -n on staged files
.githooks/pre-push    # bench-test and Ruff on tracked Python files
.claude/              # Statusline command + Claude Code rules, skills and settings
.codex/               # Codex CLI config
ghostty/              # Ghostty terminal config
home/                 # Dotfile templates symlinked via Stow; .config/mise/ holds the mise config
docs/                 # setup.md (Mac), linux.md, migrate.md, commands.md, path-stores.md, transcription.md, theming.md
                      # Mac desktop snapshots, fonts and secret key names, shared buns.txt; repos.txt is the Linux checkout checklist
```

## Conventions

- Modern CLI tools: `eza` (ls), `bat` (cat), `fd` (find), `rg` (grep), `xh` (curl)
- Internal paths use `$ZSH_SETTINGS_DIR` (set by `init.zsh` self-discovery, no hardcoded install location)
- Stow `home/` and exactly one platform's `home/`. Keep Bun, Node, uv and settings in `home/.config/mise/config.toml`, additions in each overlay's `.config/mise/conf.d/platform-tools.toml` without overrides. Use project configs for Java, Go and Rust.
- Keep desktop apps, shell and GNU tools, four on-demand agent providers and `cswap` on macOS. Project checkouts, development toolchains, Docker, the T3 service and maintenance schedules belong on Linux. `bin/bench-test` checks the package lists, Stow links, installer and doctor boundaries and read-only export.
- Keep Pi's Qwen4 providers in shared `home/`: Splash on macOS loopback port 8001, Strata on Linux loopback port 8002. `bin/bench-test` checks the config. Cross-host access uses the [on-demand SSH tunnel](docs/setup.md#local-inference-on-macos), not a Mac LaunchAgent.
- After an authorized restow, verify the live links with `bench-doctor`, the loaded files with `mise config ls`, and the Mac CLI with `cd ~ && yt-dlp --version`.
- Keep Apple Silicon Homebrew paths in `macos/` and Mac snapshots in `docs/` (review). Intel Macs are not supported.

## Checks

`just test` runs `bin/bench-test`, `just lint` runs Ruff and shellcheck on the file lists the Git hooks use. Run both before a push; the pre-push hook repeats the tests and Ruff. A command a person runs is documented in `docs/commands.md`, a new docs page is linked from the README's documentation list.

## Defaults ownership

Curate defaults in the repository. `bench-export` only reports Mac Brewfile drift or Linux inventory. It never writes snapshots or copies live files into this public checkout. The Mac wizard replaces Dock, Finder sidebar and Moom settings when those steps are accepted. To capture a System Settings change for `macos.sh`: `bench-prefs-diff snap`, flip the setting, then `bench-prefs-diff diff`.

## Behavioral rules

Project rules live in `.claude/rules/*.md` (relative to this file). Files with no YAML frontmatter are always-on: read and apply them this session. Files with a `paths:` frontmatter list apply only when editing files matching those globs. Claude loads these natively and excludes the global `~/.claude/rules` here via `claudeMdExcludes`. Codex and pi must read `.claude/rules/` themselves and ignore the global set. These project rules supersede it.
