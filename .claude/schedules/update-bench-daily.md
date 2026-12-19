---
name: update-bench-daily
description: Runs the daily workbench sweep in bench at 04:30 with local standing approval.
cron: "30 4 * * *"
---

Work in this machine's bench checkout, the clone whose `origin` is `hackersandwizards/bench`. Its
path differs per machine: resolve it at run time.

Before acting, verify that the operator opted in on this host and approved the current versions
of this definition and its skill. Keep the approval in local records. If it is missing, expired
or no longer matches the host or scope, report outcome blocked. Check again after any checkout
update before running further maintenance.

Run the whole sweep in this session yourself, without a subagent, under this instruction:

> Run the `update-bench` skill end to end.
>
> **The standing approval for this schedule covers exactly these actions, each named in the
> report as the skill says. The run takes no action this list does not name, whatever the skill
> says.**
>
> - On a Mac: the actions the `update-bench` skill names in its steps and its opening test admits,
>   and one commit plus the push to `origin`. Not `install.sh`, not `macos.sh`, not `brew bundle`,
>   not `brew install` of a new formula, not `brew uninstall`, not `mas upgrade`, not
>   `softwareupdate --install`, and not `sudo` in any form.
> - On Linux: `linux/bin/bench-system-update`, which runs `sudo -n pacman -Syu --noconfirm`;
>   the read-only boot check `sudo -n sh -ec 'cat -- /boot/limine.conf; sha256sum -- /boot/vmlinuz-*'`;
>   `bench-update`; `bench-clean`, which runs `sudo -n pacman -Sc --noconfirm`, only after
>   `bench-system-update` exited 0; `bench-test`, `bench-export` and `bench-doctor`; the skill's
>   `git status`, `git fetch` and `git merge`; T3's `t3_thread_list`; `sudo -n shutdown -r +1
>   --no-wall`, only when `bench-system-update` printed `restart:` and `t3_thread_list` lists no
>   other running T3 thread, then `linux/bin/bench-system-update record-restart` once it exited 0.
>   No commit and no other `sudo`.
>
> **On both:** not a clone, not starting or stopping a service, not `sync-agent-config.sh`, and
> never a secret value written anywhere. Never answer a password prompt: a step that asks for one has failed, and it gets reported
> as failed. Leave `git status -sb` with nothing unpushed.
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
