---
name: cleanup-bench-weekly
description: Runs the weekly deep clean in bench each Sunday at 07:00 with local standing approval.
cron: "0 7 * * 0"
---

Work in this machine's bench checkout, the clone whose `origin` is `hackersandwizards/bench`. Its
path differs per machine: resolve it at run time.

Before acting, verify that the operator opted in on this host and approved the current versions
of this definition and its skill. Keep the approval in local records. If it is missing, expired
or no longer matches the host or scope, report outcome blocked. Check again after any checkout
update before running further maintenance.

Run the whole clean in this session yourself, without a subagent, under this instruction:

> Run the `cleanup-bench` skill end to end.
>
> **The standing approval for this schedule covers exactly these deletions, under the skill's
> keep rules. The run deletes nothing this list does not name, whatever the skill says.**
>
> - On a Mac, only once the skill's guard passes: `mo clean`, `mo purge --yes`, `docker builder
>   prune -af`, `docker image prune -af` and `docker volume prune -af`. Regardless of the guard:
>   old versions in `~/.cache/puppeteer`, `~/Library/Caches/ms-playwright`,
>   `~/.local/share/mise/installs`, `~/.local/share/claude/versions`,
>   `~/Library/Application Support/Claude/claude-code` and
>   `~/.codex/packages/app-server-daemon/releases`, by `mise uninstall` or a move to `~/.Trash`;
>   `brew autoremove`, `brew cleanup -s`, `bun pm cache rm`, `uv cache prune` and `~/.npm/_npx/*`
>   moved to `~/.Trash`; files in `~/.codex/sessions` and `~/.codex/archived_sessions`, entries in
>   `~/.gemini/antigravity-cli/conversations` and `~/.gemini/antigravity-cli/brain`, and folders in
>   `~/Library/Caches/claude-code-tmp/claude-$(id -u)/*/*`, each older than 14 days; `tmutil deletelocalsnapshots` for every local snapshot
>   but the newest, only below 50 GiB free.
> - On Linux: `docker builder prune -af`, `docker image prune -af`, `mise prune --yes` and
>   `uv cache prune`. No session history and no Docker volume.
>
> **Nothing else.** Not emptying the Trash, not `sudo` in any form, not an edit to
> `~/.config/mole/whitelist`, and no commit. Never answer a password prompt: a
> step that asks for one has failed, and it gets reported as failed.
>
> Nobody is present to answer questions. Make reasonable calls, say which ones you made, and report
> the decisions that need a person instead of taking them.

Optional remote maintenance requires local approval for each target and action. Use only SSH aliases
from the local `.bench-linux` file's `remote_clients` array. Probe each alias with
`ssh -o BatchMode=yes -o ControlMaster=no -o ControlPath=none -o ConnectTimeout=5 -- <alias> true`.
Skip an unreachable or powered-off client silently. Report other SSH or maintenance failures.
Use the same SSH options for the approved remote command and set its remote environment with
`export PATH="$HOME/.local/share/mise/shims:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"`.
Apply the same checks and approval limits on the client.

End with the outcome, done, deferred or blocked, and the reason for anything but done.
