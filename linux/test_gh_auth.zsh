#!/usr/bin/env zsh
set -eu

repo=${0:A:h:h}
zsh=$commands[zsh]
fixture=$(mktemp -d "$repo/.bench-gh-test.XXXXXX")
trap 'rm -rf -- "$fixture"' EXIT
mkdir -p "$fixture/bin" "$fixture/home" "$fixture/startup/linux"
: > "$fixture/startup/plugins.zsh"
: > "$fixture/startup/plugins-post.zsh"
# A fresh dump skips compinit's audit, which aborts where the zsh folders are world-writable, as on
# GitHub's Ubuntu runners.
: > "$fixture/home/.zcompdump"
cat > "$fixture/bin/gh" <<'SH'
#!/bin/sh
printf '%s\n' "${GH_BROWSER:-${FIXTURE_CONFIG_BROWSER:-${BROWSER:-system}}}" "$@"
SH
chmod +x "$fixture/bin/gh"
cp "$repo"/{init,exports,functions,fzf,aliases}.zsh "$fixture/startup/"
cp "$repo/linux/env.sh" "$fixture/startup/linux/"
for tool in mkdir mv rm; do ln -s "/bin/$tool" "$fixture/bin/$tool"; done
ln -s /usr/bin/touch "$fixture/bin/touch"
ln -s /usr/bin/true "$fixture/bin/mise"

check_gh() {
  local name=$1 browser=$2 clipboard=$3 actual expected
  shift 3
  if [[ -n $clipboard ]]; then
    expected=$(printf '%s\n' "$browser" "$1" "$2" "$clipboard" "${@:3}")
  else
    expected=$(printf '%s\n' "$browser" "$@")
  fi
  if ! actual=$(env -i HOME="$fixture/home" ZDOTDIR="$fixture/home" PATH="$fixture/bin" TERM=dumb \
    "${fixture_env[@]}" "$zsh" "${fixture_options:--dfi}" -c '
      OSTYPE=${FIXTURE_OS:-linux-gnu}
      gh_browser_before=${GH_BROWSER-unset} browser_before=${BROWSER-unset}
      source "$1"; shift
      gh "$@" || exit
      [[ ${GH_BROWSER-unset} == "$gh_browser_before" && ${BROWSER-unset} == "$browser_before" ]]
    ' _ "${fixture_source:-$repo/functions.zsh}" "$@" 2> "$fixture/stderr") || [[ -s $fixture/stderr ]]; then
    print -u2 -r -- "FAIL $name: shell or gh failed, wrote to stderr, or browser settings leaked into the shell"
    print -u2 -r -- "$(<"$fixture/stderr")"
    exit 1
  fi
  if [[ $actual != "$expected" ]]; then
    print -u2 -r -- "FAIL $name: expected ${(qqq)expected}, got ${(qqq)actual}"
    exit 1
  fi
}

typeset -a fixture_env=()
check_gh 'headless refresh defaults' echo --clipboard=false auth refresh -h github.com -s workflow
check_gh 'headless web login defaults' echo --clipboard=false auth login --web --hostname github.com
check_gh 'short web flag' echo --clipboard=false auth login -w
check_gh 'explicit clipboard flag' echo '' auth refresh --clipboard
check_gh 'explicit false clipboard flag' echo '' auth login --web --clipboard=false
check_gh 'combined web and clipboard short flags' echo '' auth login -wc
check_gh 'false web flag' system '' auth login --web=false
check_gh 'last web flag wins' system '' auth login -w --web=false
check_gh 'non-web login' system '' auth login --with-token
check_gh 'option values are not flags' echo --clipboard=false auth refresh -s -c
check_gh 'clipboard default stays before the end of options' echo --clipboard=false auth refresh --
check_gh 'other gh commands' system '' browse
fixture_env=(GH_BROWSER=custom BROWSER=other)
check_gh 'explicit GH_BROWSER' custom --clipboard=false auth refresh
fixture_env=(BROWSER=custom)
check_gh 'explicit BROWSER' custom --clipboard=false auth refresh
fixture_env=(FIXTURE_CONFIG_BROWSER=configured)
check_gh 'configured gh browser' configured --clipboard=false auth refresh
fixture_env=(DISPLAY=:0)
check_gh 'X11' system '' auth refresh
fixture_env=(WAYLAND_DISPLAY=wayland-0)
check_gh 'Wayland' system '' auth login --web
fixture_env=(FIXTURE_OS=darwin)
check_gh 'macOS' system '' auth refresh
fixture_env=()
fixture_options=-df check_gh 'noninteractive zsh' system '' auth refresh
for tool in termux-clipboard-get termux-clipboard-set; do ln -s /usr/bin/true "$fixture/bin/$tool"; done
check_gh 'usable headless clipboard backend' echo '' auth refresh
rm -- "$fixture/bin/termux-clipboard-get" "$fixture/bin/termux-clipboard-set"
fixture_source="$fixture/startup/init.zsh" check_gh 'interactive startup wires the wrapper' echo --clipboard=false auth refresh
print 'GitHub CLI authentication fixtures passed'
