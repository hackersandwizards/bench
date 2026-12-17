# shellcheck shell=bash
# Used by both interactive zsh and the maintenance scripts.
BENCH_BREW=/opt/homebrew
# shellcheck disable=SC2034  # sourced by zsh, the installer and bench-*
ANTIDOTE_SH="$BENCH_BREW/opt/antidote/share/antidote/antidote.zsh"
# Homebrew's Python is externally managed (PEP 668). The pip replay targets it.
export PIP_BREAK_SYSTEM_PACKAGES=1
# mise's npm would otherwise put global installs in its versioned directory.
export NPM_CONFIG_PREFIX="$BENCH_BREW"
