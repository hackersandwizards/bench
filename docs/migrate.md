# Move or clone to a Linux workstation

Run `bench-migrate` on your Mac or Linux source. It copies checkouts, selected settings and sign-ins, and cookies to an Arch or CachyOS workstation on your LAN. Use an SSH alias from `~/.ssh/config`, here `my-linux-host`.

## Steps

1. On a fresh target, have its administrator use `visudo` to grant your regular account passwordless sudo for `pacman` before you run [the Linux installer](linux.md#install-the-tools). Clone bench and run `./install.sh` as that account. Both ends need Python 3 and rsync 3.2.3+ (`brew install rsync` on a Mac).
2. On the source, preview the copy. `plan` creates missing target folders and copies nothing:

   ```bash
   bench-migrate plan --target my-linux-host --folder '~/dev' '~/dev' default rw
   ```

3. Run `copy`, `verify`, `repair` and `deps` with the same arguments, in that order. `copy` syncs twice and keeps replaced and deleted files under `.bench-migrate-backup/<timestamp>` in each destination. After copying again, repeat `verify` and `repair`.
4. `bench-migrate claude --target my-linux-host` copies the Claude Code settings you chose in `/config` and the per-project MCP and Remote Control choices from `~/.claude/.claude.json`. Account, machine, cache and usage keys stay on the source.
5. `bench-migrate gws --target my-linux-host` streams the source `gws` sign-in over SSH. It writes the target credentials privately and keeps the previous file as `.bak`.
6. Copy cookies for the domains you need, previewing first:

   ```bash
   bench-migrate cookies --target my-linux-host --only-target remote-t3 \
     --domains example.com --dry-run
   ```

   Drop `--dry-run` to write.
7. If the copied bench checkout includes `secrets.zsh`, set it to mode `600` on the source before copying and check the mode on the target. Otherwise create it privately in the target bench checkout and add the needed exports there. Use `chmod 600 secrets.zsh` and never commit the file.
8. `bench-migrate leftovers` lists local Git work and ignored files that differ from the copy. On the target, run `./install.sh` again so the copied checkouts get project trust.

## What stays on each host

The default copy skips Git-ignored `.bench-linux`, `.bench-migrate` and `.bench-profile` files. Set them up separately on the target.

The migration does not transfer T3 state or maintenance schedules, Qonto, GitHub (`gh`), GitLab (`glab`), pi or Codex logins, or SSH host and user keys. Sign in separately, set up the target's own schedules, and use its own SSH keys. The [Linux installer](linux.md#install-the-tools) can generate and register the target's Git SSH identity.

## A standing list: `.bench-migrate`

For repeated runs, write `target my-linux-host` and one tab-separated row per folder (`SRC DST EXCLUDES MODE`) into `.bench-migrate` (ignored by Git), then run `bench-migrate plan` or `just migrate-plan` without flags. `bench-migrate --help` gives the file format, the exclude rules and every step.

## Cookies

On macOS, `cookies` defaults to local T3, with Safari taking priority over Chrome, then T3. On Linux, Chrome takes priority over T3 and the destination must be remote. For any remote profile, name the host, profile and domains explicitly, as in step 6. Domains match exact names and subdomains. Use `remote-chrome` only to change the target's native Chrome profile, and `--restart-browser` only if the selected profile is locked.
