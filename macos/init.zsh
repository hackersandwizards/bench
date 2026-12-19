# Set the Homebrew completion path before compinit.
fpath=("$BENCH_BREW"/share/zsh/site-functions ${fpath:#/usr/local/share/zsh/site-functions})

alias b="brew"
alias localip="ipconfig getifaddr en0"

# --- GNU gap tools (macOS ships no equivalent, so no BSD/GNU ambiguity) ---
alias timeout=gtimeout
alias nproc=gnproc
alias shuf=gshuf
alias sha256sum=gsha256sum
