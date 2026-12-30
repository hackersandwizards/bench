---
name: cleanup-bench
description: >-
  Deep clean on demand on a Mac with mole and Time Machine, weekly on Linux with Docker:
  deletes what Benedikt has cleared and asks
  about anything new, for "weekly cleanup", "deep clean", "mo clean", "mo purge",
  "free disk space", "what can I delete".
allowed-tools: Bash, Read
---

# Cleanup Bench

Never `sudo`, never answer a password prompt, and never delete anything outside the steps below.
Run every `mo` command with `</dev/null` and strip its ANSI codes
(`sed 's/\x1b\[[0-9;]*[a-zA-Z]//g'`).

On Linux, step 1 only records `df -h /`, steps 2 and 7 are skipped (no mole, no Time Machine), and
step 6 covers only the Claude Code scratch folders: the disk has room for the agent histories.

## 1. Guard

`~/.config/mole/whitelist` replaces mole's built-in defaults once it exists, and both `mo clean`
and `mo purge` honour it. Skip step 2 and report the gap unless it holds every line below:

| Line | Protects |
|---|---|
| `$HOME/.Trash` | the Trash from `mo clean` |
| `$HOME/Library/Caches/antidote/*` | the zsh plugins antidote clones there |
| `$HOME/Library/Caches/claude-code-tmp/*` | Claude Code sessions' temp files |
| the path of the clone whose `origin` is `hackersandwizards/os`, followed by `/*` | Company OS, in use all day |
| `$HOME/.cache/puppeteer/*` | the Chrome for Testing builds repos pin, which `mo clean` deletes whole |
| `$HOME/Library/Application Support/Google/Chrome/*` | Benedikt's Chrome profiles, whose caches `mo clean` empties |

Record the free space from `df -h /`.

## 2. mole

`mo clean`, then `mo purge --yes`. Keep the `Tracked cleanup` and `Would free` or freed lines.

## 3. Docker (Linux only)

If `docker info` fails, skip this step and say so. Otherwise run `docker builder prune -af`
and `docker image prune -af`. Keep volumes: they hold project databases.

## 4. Shell check

`zsh -ic 'echo ok'` must print `ok` and nothing else. Only an Antidote `can't open file` gets the
rebuild below, reported. On a Mac it shows under `~/Library/Caches/antidote` and means the guard
failed; on Linux the rebuild sources `linux/env.sh` in place of `macos/env.sh`.

```bash
cd "${ZSH_SETTINGS_DIR:-$PWD}" && zsh -c 'source macos/env.sh && source "$ANTIDOTE_SH" && antidote bundle < plugins.txt > plugins.zsh && antidote bundle < plugins-post.txt > plugins-post.zsh'
```

## 5. Versions and browsers

In `~/.cache/puppeteer/*`, `~/Library/Caches/ms-playwright`, `~/.local/share/mise/installs/*`,
`~/.local/share/claude/versions`, `~/Library/Application Support/Claude/claude-code` and
`~/.codex/packages/app-server-daemon/releases`, keep the newest version, the one a symlink or
`current` names, and every version a repo under `~/dev` or `~/opt` pins: the browser builds in its
`node_modules/puppeteer-core/lib/**/revisions.js` or `playwright-core/browsers.json`, the
runtimes in `.tool-versions`, `mise.toml`, `.nvmrc`, `.node-version`, `.ruby-version` or
`packageManager`. `mise prune` misses repos mise never loaded, so it decides nothing. Skip any
version `lsof` shows open. Remove the rest with `mise uninstall`, else move it to `~/.Trash`. Then
run `brew autoremove`, `brew cleanup -s`, `bun pm cache rm` and `uv cache prune`, and move
`~/.npm/_npx/*` to `~/.Trash`.

On Linux, run only `mise prune --yes`, `uv cache prune` and `uv python uninstall <version>`, the last
for each full version (`3.x.y`) under `~/.local/share/uv/python` except the newest and any in use:

- the `home` line of a `pyvenv.cfg` under `~/dev`, `~/opt`, `~/.local/share` or `~/.cache` names it
- a `.python-version`, `mise.toml` or `.tool-versions` under `~/dev` or `~/opt` pins it
- a running process uses it (`/proc/*/exe`)

Search with `find`, which reads hidden and ignored files. `home` and pins mostly name only the minor
version (`cpython-3.x-linux-…`, `3.x`), which keeps every patch version of it.

`pacman -Qtdq` lists orphaned packages: report them, removing one needs `sudo`.

## 6. Histories

Agent histories are kept 14 days. Delete each path these `find` calls list:

- `find ~/.codex/sessions ~/.codex/archived_sessions -type f -mtime +14`
- `find ~/.gemini/antigravity-cli/conversations ~/.gemini/antigravity-cli/brain -mindepth 1 -maxdepth 1 -mtime +14`
- each scratch folder `~/Library/Caches/claude-code-tmp/claude-$(id -u)/*/*`, on Linux
  `${XDG_CACHE_HOME:-~/.cache}/claude-code-tmp/claude-$(id -u)/*/*`, for which `find <folder> -mtime -14 -print -quit` prints nothing

Claude Code's transcripts follow its own `cleanupPeriodDays` setting. T3's threads and database are not this step's.

## 7. Time Machine snapshots

Only when `df -k /` shows under 52428800 KiB (50 GiB) available; otherwise skip this step. Record
the dates `tmutil listlocalsnapshotdates /` lists and `df -h /`. Delete every date but the newest,
oldest first, each with `tmutil deletelocalsnapshots <date> </dev/null`, which needs no `sudo`.
Record both again.

## 8. Report

- free space before and after
- on Linux, Docker's reclaimed space, verbatim
- each version removed in step 5, and on a Mac each kept with the repo that pins it
- the shell check result
- on a Mac: step 7's snapshot count and free space before and after or that it was skipped, and
  that the snapshots kept hold deleted space until macOS expires them after 24 hours; the mole
  lines verbatim; per store in step 6, the count and size deleted;
  the Trash with its size, for Benedikt to empty in Finder
- on Linux, the scratch folders and Python versions removed, with sizes, and the orphaned packages
  from step 5
- as a question, anything `mo clean` lists under `Large files` beyond Mail data, Time Machine
  local snapshots, Docker storage, OrbStack data and mise Java installs, which Benedikt keeps
