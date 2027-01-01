#!/usr/bin/env bash
# Print the physical path of the Claude Defense profile under $1 (default $HOME), or fail where a
# symlink would share its private state. macOS names the Keychain item after the path's spelling,
# so every caller takes it from here.
set -euo pipefail

profile="$(cd -P "${1:-$HOME}" && pwd -P)/.claude-defense"
if [[ -L $profile || ( -e $profile && ! -d $profile ) ]]; then
  echo "$profile must be a real directory; move it away, then run bench-claude-defense." >&2
  exit 1
fi
for item in .credentials.json .claude.json sessions projects history.jsonl; do
  if [[ -L $profile/$item ]]; then
    echo "$profile/$item is a symlink and would share private state with another profile; remove the link and try again." >&2
    exit 1
  fi
done
printf '%s\n' "$profile"
