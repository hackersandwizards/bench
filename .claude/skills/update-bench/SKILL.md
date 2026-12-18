---
name: update-bench
description: >-
  Maintain this machine on demand on macOS or daily on Linux: update, clean, check drift
  and triage every warning, for "ua", "cleanup", "update the machine", "update the bench",
  "daily sweep", "what needs updating here".
allowed-tools: Bash, Read, Edit, Grep, Glob
---

# Update Bench

**The run fixes what is reversible, needs no password, and carries no judgment about what the
baseline should be. Everything else it reports, with the command that fixes it.** Never answer a
password prompt, never reach for `sudo` beyond the `sudo -n` commands this file names for Linux,
never bypass the pre-commit hook, never write a secret
value.

Never retry a `bench-*` script and never re-run one with a password: a failed step downgrades to a warn on its own and the run continues. A catch-up run is a normal run.

## The scripts

| Script | Effect | Step |
|---|---|---|
| `bench-test` | reads fixtures only, exits non-zero on failure | 1 and 5 |
| `bench-update` | mutates the machine | 2 |
| `bench-clean` | deletes caches, the cache of the Claude app hosting this run included | 2 |
| `bench-export` | read-only: Mac Brewfile drift or Linux inventory | 3 |
| `bench-doctor` | read-only | 4 |
| `linux/bin/bench-system-update` | Linux only: Arch news gate, system update, restart decision | 2 and 7 |

`bench-clean` purges the hosting app's cache, so it runs before anything is written to the repo.

## Execution Flow

### 1. Preflight and pull

Work in `${ZSH_SETTINGS_DIR:-$PWD}`. Stop and say so if that is not this checkout.

Run `git status` and record every file it reports as modified, staged or untracked. That is this
run's exclusion set: another session shares this tree, so nothing in it may be edited or committed
here. Step 6 re-derives it.

`git fetch origin`, then:

- Fast-forwards or already current: `git merge --ff-only origin/main`.
- Refused, local commits ahead: `git merge origin/main`.
- Refused over local modifications: skip the pull, say so, carry on against the tree as it stands.
- Fetch cannot reach origin: continue offline. Step 6 keeps the commit for the next run.

Then `bench-test`. Red stops the run before anything touches the machine; name the failed
assertions.

### 2. Update the machine

On Linux, `linux/bin/bench-system-update` comes first: it reads the Arch news, runs
`sudo -n pacman -Syu --noconfirm` and decides on a restart. Keep its whole output for the report;
each `pacnew:` line goes to "Needs a human". Then, on both systems, `bench-update`, and
`bench-clean`, which on Linux empties the pacman cache with `sudo -n`, only where
`bench-system-update` exited 0. That is `ua && cleanup`.

Keep the full output; the warn lines are this step's product. Shapes to read correctly:

- A failed cask upgrade is an installer asking for a password. Report `brew upgrade --cask <name>`
  for a terminal and move on.
- Every step failing at once is one network problem, not fifteen findings. Say that instead.
- A skipped Homebrew block is `brew_bottles_supported` false: macOS is newer than brew's bottles.
  Nothing to fix, and it clears itself.
- `mise upgrade --prune` deletes the tool versions an upgrade replaced, and `mise prune` the ones
  no tracked config selects. Repeat every removal they name in the report. Adopting a newer major line pinned in `home/.config/mise/config.toml` is a
  human's call, not a silent config edit.

### 3. Check inventory

Run `bench-export`. On Linux it prints the package and tool inventories. On macOS report
undeclared packages without adding them to the client Brewfile or uninstalling them.
Keep the repository's desktop snapshots and dotfiles unchanged.

### 4. Triage

`bench-doctor`. Triage every warning from all steps, including commands the run issues itself.

A tool's own `Warning:` line is a warn too. Trace it to the bench step or repository file that
causes it before calling it expected: the step that prints it is often not the step that causes it,
and a variable `exports.zsh` sets reaches every brew command.

Check that the next run of the same step does not undo a fix.

**Fixed by the run.** Every warn whose remedy passes the test this skill opens
with, whichever tool printed it and whether or not this file names it.
 
The test also admits a repair scoped to the one formula that `bench-update` or `bench-doctor`
reports broken or unlinked in the same run: `brew reinstall <formula>` (with
`--build-from-source` when the bottle does not match the running macOS), `brew link <formula>`,
and `brew link --overwrite <formula>` once the plain form failed on a file conflict. It also admits
a fix to the `bin/bench-*` script that prints a warn it can never clear, gated by step 5. Benedikt
allows npm install scripts: for `install-scripts ... blocked`, set `dangerously-allow-all-scripts=true`
in the `.npmrc` of the install that blocked them, then `npm rebuild` the named packages. Name each
repair in the report with the error that justified it and the command that undoes it. A warn that
passes the test and sits under "needs a human" is a mistake.

**Needs a human.** Anything wanting a password, a browser login, a UI action, a font backup or a
logout; anything whose remedy is `install.sh`, `macos.sh` or `brew bundle`, which replay a whole
machine; a Stow warn, its `stow` command included: `bench-update` restows by itself only while no untracked file
sits in a Stow package, since a restow also links every file a tool wrote into `home/` through a folded
folder, and a human moves those out of the public repo first; a
stopped `skhd`, which may have been stopped on purpose. One line each, with the command doctor gave, where it gave one.

Report desktop drift and moved checkouts for review rather than rewriting the snapshots or checkout list.

Do not start `sync-agent-config.sh`: it pushes into every repository the hub lists, and this run owns one.

### 5. Gate

`bench-test` again, now asking whether this run broke the tree. Red blocks the commit. Fix it if
this run caused it; report it and stop if step 1 was already red.

Never edit a file in the exclusion set to get past the gate. A betterleaks hit stops the commit and
gets reported; an allowlist is a human's call.

### 6. Commit and push

Re-run `git status` and drop any path that became dirty since step 1 without a write of yours. Name
the remaining paths as the `git commit` pathspec. One commit: one line, then a short
body naming what changed. Nothing to commit is the normal quiet-day outcome.

Push. `origin` carries two push URLs, so a partial failure exits non-zero and the next run pushes
what already landed as a no-op. A rejection because `origin/main` moved mid-run gets one
`git fetch origin && git merge origin/main` and one more push. Once. A second rejection is a
report, not a third attempt. Never force-push, never reset.

### 7. Restart (Linux only)

Only where step 2's last line was `restart:<reason>`, check that no other T3 thread runs: T3's
`t3_thread_list` with `allProjects` and `includeSubagents` true and `statuses` `preparing`,
`queued`, `starting`, `running` and `waiting`, paged through `cursor` until `nextCursor` is null,
lists no thread besides the `currentThreadId` it returns. Without that tool, or on an error or an
answer without those fields, no restart.

Then `sudo -n shutdown -r +1 --no-wall` as the last command, and only after it exited 0,
`linux/bin/bench-system-update record-restart`. The report names the restart and
`sudo shutdown -c`, which cancels it within the minute, only when the shutdown command exited 0. A
thread that starts within that minute ends with the restart: an accepted risk. A restart left out
is due again in the next run.

### 8. Report

Report, in this order and short:

- what changed on the machine, and every warn steps 2 and 3 printed, verbatim
- what the run fixed in the repo
- what needs a human, including package and desktop drift
- the gate result, the commit and the push
- on Linux: `bench-system-update`'s last line, the snap-pac snapshot numbers in its output, and
  whether step 7 restarted
