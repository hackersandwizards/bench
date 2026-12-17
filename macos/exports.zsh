source "$ZSH_SETTINGS_DIR/macos/env.sh"
path=(
  "$ZSH_SETTINGS_DIR/macos/bin"
  "$BENCH_BREW/opt/rustup/bin"
  "$HOME/.cargo/bin" "$HOME/go/bin" "$HOME/.t3/bin"
  "$BENCH_BREW/opt/python@3.14/libexec/bin"
  "$BENCH_BREW/opt/unzip/bin"
  "$BENCH_BREW/share/google-cloud-sdk/bin"
  "$BENCH_BREW/bin" "$BENCH_BREW/sbin"
  "${path[@]}"
)

# Ask mode (plan-then-confirm prompt before install/upgrade/reinstall) became the
# default in recent Homebrew; HOMEBREW_NO_ASK is the documented opt-out so update
# runs (`ua`) and manual upgrades proceed unattended. A bare `--ask` still overrides.
export HOMEBREW_NO_ASK=1
export HOMEBREW_NO_ENV_HINTS=1
