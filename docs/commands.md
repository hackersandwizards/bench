# Commands

Every command in `bin/` and `linux/bin/`, and what it does on each system. Flags: each command's `--help`. The [justfile](../justfile) wraps the common ones; `just` lists them.

## Both systems

- `bench-doctor`: verify the machine setup and see the sign-in command for any missing login. On macOS it checks the client Brewfile, Splash and desktop settings. On Linux it also checks T3 maintenance tasks and SSH for GitHub or GitLab remotes under `~/dev`.
- `bench-update` (`ua`) upgrades Homebrew, Antidote, mise tools, global packages and pi extensions. It refreshes both Stow packages before updating mise and skips mise if a conflicting file blocks Stow. On Linux it leaves system upgrades to the package manager.
- `bench-export` is read-only. On macOS it lists installed Homebrew leaves and casks outside the client Brewfile. On Linux it prints the package, mise and Bun inventories.
- `bench-clean` (`cleanup`) prunes stale Claude and Codex project entries and Claude file-watcher probes older than one day. Use `bench-clean --agent-stores-only` to run just that sweep. A full clean on either OS also sweeps stale Codex images (30 days) and T3 provider logs (14 days). It deletes a Codex session only when the session and all its descendants are older than 30 days. Add `--dry-run` to preview the sweeps without writing a log.
- `bench-clean --puppeteer-only` sweeps only the shared Chrome for Testing cache: idle archives older than one day and unpinned builds untouched for seven days. It checks installed Puppeteer revisions in `~/dev` (except `_archive`), `~/opt` and global Bun installs, keeps the newest complete build per browser and platform, and needs an all-user `lsof` scan (non-interactive sudo unless root). Add `--dry-run` to list the candidates.
- `bench-paths <old> [<new>]`: before moving a folder, list every reference to it; `--apply` after the move. The stores it covers: [path-stores.md](path-stores.md).
- `bench-migrate`: copy checkouts, settings, sign-ins and cookies to another machine. [Move or clone](migrate.md).
- `bench-claude-defense`: set up `~/.claude-defense`, a second Claude Code profile with its own sign-in, sessions and history, and add it to T3 Code as the Claude Defense provider, hiding Sonnet 5.6, Mythos 5.1 and 5.2 and every model already hidden for Claude so only Opus 5.6 stays visible on the baseline; your other T3 settings stay as they are. It links `settings.json`, `CLAUDE.md`, `rules`, `skills` and `agents` from `~/.claude`, and grants the profile trust for the hub, bench, the checkouts the [hub step](linux.md#agent-configuration-hub) trusts and the checkouts under `~/dev` and `~/opt` you already accepted in `~/.claude`. Then sign in with `claude-defense auth login`. Setup, the installers and `claude-defense` refuse a profile that is itself a symlink or holds one in place of its sign-in, config, `sessions`, `projects` or `history.jsonl`. Run it again after `~/.claude` gains one of those items. Changing T3 Code's settings needs a shell outside T3 on Linux and a stopped T3 server on macOS; `--profile-only` skips them. Later installer runs keep the provider while the folder exists.
- `claude-defense`: run Claude Code on that profile; every argument, `--help` included, goes to `claude`. Like the `claude` shell function, it loads the folder's `.mcp.json`. `cldd` adds `--dangerously-skip-permissions`.
- `calcopy <ops.json>` corrects iCloud events over CalDAV (Python 3.11+). Export `ICLOUD_CALDAV_USER` and `ICLOUD_CALDAV_PASSWORD` (an app-specific password) in `secrets.zsh`. Run `calcopy ask` for setup help or `calcopy status` to list calendars. Family is excluded. `show`, `move` and `delete` take `instance`, a day's original start in UTC, to act on one day of a series; without it, changing a series stops.
- `bench-browser-profile`: create an ephemeral `0700` Chromium `--user-data-dir` (`dir`), a `0600` Playwright `storageState` JSON (`storage-state [--domain ...]`), or run a command with both exported and auto-cleaned on exit (`run -- <cmd>`), seeded from T3's server-browser cookies.
- `bench-chrome-mcp.mjs`: the Chrome DevTools MCP launcher the repository's MCP configs start; cookie seeding is described in [linux.md](linux.md#chrome-and-the-remote-browser).
- `bench-test`: the repository's tests (`just test`).
- `ZSH_PROFILE=1 zsh -i -c exit`: profile shell startup.

In a terminal, `bench-update` and `bench-clean` show each step's result and duration, the tail of failed tool output, and the cleanup reports. No log is kept: a failed step shows its last 80 lines, and `BENCH_OUTPUT=stream` shows everything. With redirected stdout, tool output streams as it runs. Set `BENCH_OUTPUT=stream` or `BENCH_OUTPUT=quiet` to choose the mode explicitly. Use stream mode if an installer writes its prompt to stdout or stderr.

## macOS

- `bench-clean` also clears caches and `.DS_Store` files. It sweeps finished Claude temp entries and per-run leftovers in `$TMPDIR`, including Playwright transform caches older than two days when neither the entry nor its contents are recent or open.
- `bench-prefs-diff snap`, change the setting in System Settings, then `bench-prefs-diff diff`: shows what changed, as `defaults` keys for `macos.sh`.
- `transcribe <file>` writes a transcript and subtitles using Cohere Transcribe 2. [Transcription guide](transcription.md).
- `safari-favorites`: export or merge the Safari favorites bar.
- `splash serve` and `ssh -N`: start Qwen4-35B-A3B and connect to the workstation on demand. [Local inference on macOS](setup.md#local-inference-on-macos).

## Linux

- `bench-clean` also clears package, mise and Docker builder caches and sweeps owned Playwright, Pi and Node temp entries older than seven days only when neither the entry nor its contents are recent or open. It also sweeps finished Claude temp entries under `~/.cache/claude-code-tmp` (or `CLAUDE_CODE_TMPDIR` or `XDG_CACHE_HOME`) only after seven days without changes. Both temp sweeps need non-interactive sudo for an all-user open-file scan. The Claude sweep also stops if a running Claude process has no matching session record. Use `bench-clean --dry-run` to preview the savings.
- `bench-system-update check-boot` verifies Limine's default kernel and boot images without updating packages or changing restart state. The daily schedule runs the full update: [linux.md](linux.md#maintenance-schedules).
- `bench-gitlab-runner`: one GitLab runner for all repositories of a group. [Linux setup](linux.md#gitlab-runner).
- `bench-install-chrome` and `bench-remote-browser`: [Linux setup](linux.md#chrome-and-the-remote-browser).
- `bench-install-strata`: install the Qwen4-35B-A3B runtime and system unit without starting it. [Local inference on Linux](linux.md#local-inference-on-amd-rx-9070-xt).
