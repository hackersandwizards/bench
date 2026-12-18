# mise shims serve non-interactive shells and apps; interactive shells get
# `mise activate` from init.zsh on top.
if [[ $OSTYPE == darwin* ]]; then
  source "$ZSH_SETTINGS_DIR/macos/exports.zsh"
  export CLAUDE_CODE_TMPDIR="$HOME/Library/Caches/claude-code-tmp"
else
  source "$ZSH_SETTINGS_DIR/linux/env.sh"
  export QONTO_CLI_STORE_CLEARTEXT=1
  export CLAUDE_CODE_TMPDIR="${XDG_CACHE_HOME:-$HOME/.cache}/claude-code-tmp"
  path=("$ZSH_SETTINGS_DIR/linux/bin" "$HOME/.t3/bin" "${path[@]}")
fi
path=("$ZSH_SETTINGS_DIR/bin" "$HOME/.local/bin" "$HOME/.local/share/mise/shims" "${path[@]}")

export LANG="en_US.UTF-8"

export EDITOR="vim"
export VISUAL="vim"

export CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1

# Default to ~/.claude/.claude.json only when it exists and stdout is a TTY.
# The desktop app reads its environment from a shell without a TTY and uses ~/.claude.json.
# The empty secure storage default keeps terminal logins in the default keychain item.
if [[ -t 1 && -f $HOME/.claude/.claude.json ]]; then
  export CLAUDE_CONFIG_DIR="${CLAUDE_CONFIG_DIR-$HOME/.claude}"
  export CLAUDE_SECURESTORAGE_CONFIG_DIR="${CLAUDE_SECURESTORAGE_CONFIG_DIR-}"
fi

export BAT_THEME="ansi"

export RIPGREP_CONFIG_PATH="$ZSH_SETTINGS_DIR/ripgreprc"

# astro and vite call module.enableCompileCache(). Bun keys each entry by file path and never
# evicts, so every build's content-hashed chunks add entries to $TMPDIR/node-compile-cache without
# bound (53 GB in two days). ~/.claude/settings.json sets the same for Claude sessions.
export NODE_DISABLE_COMPILE_CACHE=1

# Bun never prunes its runtime transpiler cache (~/Library/Caches/bun/@t@): each Company OS check
# serving dist/server/entry.mjs adds a ~177 MB entry, 20-40 GB a day. Same in ~/.claude/settings.json.
export BUN_RUNTIME_TRANSPILER_CACHE_PATH=0

# agy takes one auto-compaction threshold for every model it runs. 400K is the limit Claude Code
# sets for the Anthropic models, which agy offers too. Same in ~/.claude/settings.json.
export AGY_CLI_AUTO_COMPACT_OVERRIDE=400K

[[ -f "$ZSH_SETTINGS_DIR/secrets.zsh" ]] && source "$ZSH_SETTINGS_DIR/secrets.zsh"
