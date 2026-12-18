#!/usr/bin/env bash
set -eu

installer_dir=$(dirname "$0")
# shellcheck disable=SC2016  # Literal startup lines.
expected='export PATH="$HOME/bin:$PATH"
# Added by Antigravity CLI installer
export PATH="$HOME/another/bin:$PATH"'
# shellcheck disable=SC2016  # Literal startup lines.
fixture='# Added by Antigravity CLI installer
export PATH="$HOME/.local/bin:$PATH"
'"$expected"
actual=$(sed -E -f "$installer_dir/agy-path.sed" <<< "$fixture") || {
  echo "Antigravity PATH fixture: installer cleanup is missing" >&2
  exit 1
}
[[ $actual == "$expected" ]]
