# Set the completion path before compinit and load fzf before the history bindings.
fpath=("$BENCH_BREW"/share/zsh/site-functions ${fpath:#/usr/local/share/zsh/site-functions})

# --- Completion & key bindings (interactive shells only) ---
# Both scripts save and restore the whole option set via `eval options=(...)`,
# which trips "(eval):1: can't change option: zle". zle is read-only, so
# restoring it errors. The bindings still install; the error is pure noise on
# every shell start, so silence both. (completion.zsh also emits harmless
# compdef warnings, since it is sourced before compinit.)
if [[ $- == *i* ]]; then
  source "$BENCH_BREW/opt/fzf/shell/completion.zsh" 2>/dev/null
  source "$BENCH_BREW/opt/fzf/shell/key-bindings.zsh" 2>/dev/null
fi

alias b="brew"
alias localip="ipconfig getifaddr en0"

# --- GNU gap tools (macOS ships no equivalent, so no BSD/GNU ambiguity) ---
alias timeout=gtimeout
alias nproc=gnproc
alias shuf=gshuf
alias sha256sum=gsha256sum

# Deferred completions: lazy-loaded, ~10ms saved at startup.
# Trade-off: tab-complete on gcloud is silent until the command is run once per
# session, direct invocations always work.
# Stub only when the SDK exists: on a fresh machine the stub's `source` would
# error where the shell's own "command not found" is the honest answer.
if [[ -f $BENCH_BREW/share/google-cloud-sdk/completion.zsh.inc ]]; then
  function gcloud() {
    unfunction gcloud
    source "$BENCH_BREW/share/google-cloud-sdk/completion.zsh.inc"
    gcloud "$@"
  }
fi
