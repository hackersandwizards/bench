#!/usr/bin/env bash
set -u

system=$(uname -s) || exit 1
case "$system" in
  Darwin) exec "$(dirname "$0")/macos/install.sh" "$@" ;;
  Linux)  exec "$(dirname "$0")/linux/install.sh" "$@" ;;
  *) echo "bench: unsupported system: $system" >&2; exit 1 ;;
esac
