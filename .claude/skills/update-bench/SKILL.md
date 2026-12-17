---
name: update-bench
description: >-
  Daily maintenance of this machine and repo, updating, cleaning, re-exporting docs/ and home/
  and triaging every warning, for "ua", "cleanup", "update the machine", "update the bench",
  "daily sweep", "what needs updating here".
allowed-tools: Bash, Read, Edit, Grep, Glob
---

# Update Bench

**The run fixes what is reversible, needs no password, and carries no judgment about what the
baseline should be. Everything else it reports, with the command that fixes it.** Never answer a
password prompt, never reach for `sudo` beyond the two `sudo -n` commands this file names for
Linux, never bypass the pre-commit hook, never write a secret
value.

Never retry a `bench-*` script and never re-run one with a password: a failed step downgrades to a warn on its own and the run continues. A catch-up run is a normal run.

## The scripts

| Script | Effect | Step |
|---|---|---|
| `bench-test` | reads fixtures only, exits non-zero on failure | 1 and 5 |
| `bench-update` | mutates the machine | 2 |
| `bench-clean` | deletes caches, the cache of the Claude app hosting this run included | 2 |
| `bench-export` | writes `docs/` and `home/`, reports Brewfile drift without writing it | 3 |
| `bench-doctor` | read-only | 4 |

`bench-clean` purges the hosting app's cache, so it runs before anything is written to the repo.

## Execution Flow

### 1. Preflight and pull

Work in `${ZSH_SETTINGS_DIR:-$PWD}`. Stop and say so if that is not this checkout.

Run `git status` and record every file it reports as modified, staged or untracked. That is this
run's exclusion set: another session shares this tree, so nothing in it may be edited or committed
here. Step 6 re-derives it. A snapshot file that `bench-export` rewrites whole is never in the
exclusion set: step 3 writes it again and step 6 commits it.

`git fetch origin`, then:

- Fast-forwards or already current: `git merge --ff-only origin/main`.
- Refused, local commits ahead: `git merge origin/main`.
- Refused over local modifications: skip the pull, say so, carry on against the tree as it stands.
- Fetch cannot reach origin: continue offline. Step 6 keeps the commit for the next run.

Then `bench-test`. Red stops the run before anything touches the machine; name the failed
assertions.

### 2. Update the machine

On Linux, the system update in "Linux system update" below comes first. Then, on both systems,
`bench-update`, then `bench-clean`, which on Linux empties the pacman cache with `sudo -n`. That
is `ua && cleanup`. Where the system update failed, Linux runs `bench-update` alone.


Keep the full output; the warn lines are this step's product. Shapes to read correctly:

- A failed cask upgrade is an installer asking for a password. Report `brew upgrade --cask <name>`
  for a terminal and move on.
- Every step failing at once is one network problem, not fifteen findings. Say that instead.
- A skipped Homebrew block is `brew_bottles_supported` false: macOS is newer than brew's bottles.
  Nothing to fix, and it clears itself.
- `mise upgrade --prune` deletes the tool versions an upgrade replaced, and `mise prune` the ones
  no tracked config selects. Repeat every removal they name in the report. Adopting a newer major line pinned in `home/.config/mise/config.toml` is a
  human's call, not a silent config edit.

#### Linux system update

Arch news is the only source: CachyOS publishes no news feed, so its own changes go unread.

1. **News.** The last successful upgrade is the newest `starting full system upgrade` followed by
   `transaction completed` in `/var/log/pacman.log`:
   `awk '/\[PACMAN\] Running/{s=""} /\[PACMAN\] starting full system upgrade/{s=substr($1,2,24)} /\[ALPM\] transaction completed/ && s!=""{t=s} END{print t}' /var/log/pacman.log`.
   Fetch `curl -fsS https://archlinux.org/feeds/news/` and read every item
   whose `pubDate` is later. An item asking for manual intervention for a package installed by
   `pacman -Qq <name>` (exit 0) stops the system update. So does any doubt: no such log line, a
   failed fetch, a feed or date `date -d` cannot read, or a `pacman -Qq` exit other than 0 or 1. A
   stop means no system update and no restart this run, and the report names the reason or the
   item's title and link.
2. **Update.** `sudo -n pacman -Syu --noconfirm > "$out" 2>&1`, with `$out` a file from `mktemp`.
   It failed when it exits non-zero, a password request included, or when
   `grep -E '^error:|==> ERROR|command failed|failed to' "$out"` hits, since pacman exits 0 after
   a failed hook. A failure means
   no restart and no `bench-clean` this run, and the report quotes the hit lines. Read the whole
   file for the snap-pac snapshot numbers and for every `.pacnew` or `.pacsave` path, each of which
   goes to "Needs a human".

### 3. Refresh the repo's picture of the machine

On Linux, `bench-export` only prints the inventories: the rest of this step and step 4's "Resolved
by the export" are the Mac's.

`bench-export`. It rewrites the `docs/` snapshots, union-merges `docs/fonts.txt`, and copies each
real file in `$HOME` that `home/` tracks back into `home/`, except a real `~/.ssh/config`, which it
names in a warn and leaves to a human.

It also lists installed `brew leaves` and casks the Brewfile does not declare, and refuses to write
them. Add each by hand, in the section its neighbours sit in, with the `brew desc <name>` line as the
comment above a formula. Name every addition in the commit body and the report.

Never prune `docs/fonts.txt`, and never `brew bundle dump --force`. `bin/bench-export` says why.
Commit every line the union adds, entries an earlier commit pruned by hand included.

### 4. Triage

`bench-doctor`. Sort every warn the run sees into three buckets, all three of which appear in the
report: those steps 2 and 3 print, and those from any command the run issues itself, such as a
check of an export diff.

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

**Resolved by the export.** `bench-export` settles Dock, Finder sidebar and Safari favorites drift
machine-is-truth, which `CLAUDE.md` ("Defaults ownership") pre-authorizes, and repoints a `docs/repos.txt` entry whose
clone it locates at another path or under a new name. Report which way each snapshot went, from
`git diff --stat -- docs/`. Step 5 owns the case where that direction is wrong.

Do not start `sync-agent-config.sh`: it pushes into every repository the hub lists, and this run owns one.

### 5. Gate

`bench-test` again, now asking whether this run broke the tree. Red blocks the commit. Fix it if
this run caused it; report it and stop if step 1 was already red.

Its assertions run against fixtures, not against the snapshots `bench-export` just wrote, so read
`git diff -- docs/ home/` as well. Commit a removal like any other change: `dump_to` keeps the
previous snapshot whenever a dumper exits non-zero, so a shorter file means the dumper ran and the
entries are gone. What that leaves is a dumper that succeeds and enumerates almost nothing.

**So the gate is emptiness, not proportion, and it has an exit.** A snapshot that falls to a handful
of lines gets its dumper run once more by hand. Identical output twice is the machine, and it is
committed with the count named in the report. Different output is a flaky dumper: revert that one
with `git show HEAD:<path> > <path>`, commit the rest, and report it. **Never revert a shrink you
have confirmed, however large:** the next export reproduces it.

`docs/fonts.txt` is a union and cannot shrink at all, so any deletion there stops the same way.
`docs/moom.plist` is generated XML, so judge that one by size rather than by lines.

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

Restart when all three hold, else the report names the one that failed:

- step 2's pacman ran and did not fail;
- this prints `restart <kernel>`. It compares the running kernel with the newest `vmlinuz` of the
  same kernel package on disk, and looks for firmware, microcode, glibc or systemd changed since
  boot: every running process, PID 1 included, keeps the old glibc and systemd until a restart.
  Anything it cannot read prints `unknown`, which means no restart:

  ```bash
  bash <<'EOF'
  m=/usr/lib/modules r=$(uname -r) log=/var/log/pacman.log
  s=${XDG_STATE_HOME:-$HOME/.local/state}/bench-restart
  base=$(cat "$m/$r/pkgbase" 2>/dev/null || cat "$m"/*/pkgbase 2>/dev/null | sort -u)
  [[ -n $base && $base != *$'\n'* ]] || { echo "unknown: kernel package"; exit; }
  k=$(for d in "$m"/*/; do [[ $(cat "$d/pkgbase" 2>/dev/null) == "$base" && -f $d/vmlinuz ]] && echo "$(stat -c %Y "$d/vmlinuz") $(basename "$d")"; done | sort -n | tail -1 | cut -d' ' -f2)
  [[ -n $k ]] || { echo "unknown: no vmlinuz for $base"; exit; }
  up=$(cut -d. -f1 /proc/uptime 2>/dev/null); [[ $up =~ ^[0-9]+$ && -r $log ]] || { echo "unknown: boot time or log"; exit; }
  boot=$(( $(date +%s) - up )) libs=
  while read -r ts _; do t=$(date -d "${ts:1:24}" +%s 2>/dev/null) || { echo "unknown: log time $ts"; exit; }; (( t > boot )) && libs=y; done < <(grep -E '\[ALPM\] (upgraded|installed) (glibc|systemd|linux-firmware[^ ]*|amd-ucode|intel-ucode) ' "$log")
  [[ $k != "$r" || -n $libs ]] || { echo current; exit; }
  find /boot -name "initramfs-$base*" -newer "$m/$k/vmlinuz" 2>/dev/null | grep -q . || { echo "unknown: no boot image newer than $k"; exit; }
  { read -r day last < "$s"; } 2>/dev/null
  [[ $day == "$(date +%F)" ]] && { echo "held: restarted today"; exit; }
  [[ $k != "$r" && $last == "$k" ]] && { echo "held: the last restart did not boot $k"; exit; }
  echo "restart $k"
  EOF
  ```

- no other T3 thread runs: T3's `t3_thread_list` with `allProjects` and `includeSubagents` true and
  `statuses` `preparing`, `queued`, `starting`, `running` and `waiting`, paged through `cursor`
  until `nextCursor` is null, lists no thread besides the `currentThreadId` it returns. Without that
  tool, or on an error or an answer without those fields, no restart.

Then, as the last command, with the kernel the check printed:
`mkdir -p "${XDG_STATE_HOME:-$HOME/.local/state}" && echo "$(date +%F) <kernel>" > "${XDG_STATE_HOME:-$HOME/.local/state}/bench-restart" && sudo -n shutdown -r +1 --no-wall`.
The report names the restart and `sudo shutdown -c`, which cancels it within the minute, only when
that command exited 0. A thread that starts within that minute ends with the restart: an accepted
risk. A restart left out is due again in the next run, which checks the machine's state.

### 8. Report

Report, in this order and short:

- what changed on the machine, and every warn steps 2 and 3 printed, verbatim
- what the run fixed in the repo, each Brewfile addition named
- what needs a human, one line each with the command
- what the export decided for you, with the snapshot diffs
- the gate result, the commit and the push
- on Linux: the news items read, the pacman result with its snapshot numbers, and the restart
  decision of step 7 with the line its check printed
