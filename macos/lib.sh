# shellcheck shell=bash
# shellcheck source-path=SCRIPTDIR
# shellcheck source=env.sh
. "$REPO_ROOT/macos/env.sh"
export PATH="$BENCH_BREW/opt/python@3.14/libexec/bin:$PATH"

save_mac_profile() {
  local file="$REPO_ROOT/.bench-profile" tmp
  if [[ $# != 2 || $1 != --profile || ( ${2:-} != thin && ${2:-} != full ) ]]; then
    echo "Usage: ./install.sh [--profile full|thin]" >&2
    return 1
  fi
  if [[ -d $file ]]; then echo "$file must be a file, not a directory" >&2; return 1; fi
  tmp=$(mktemp "$file.XXXXXX") || return 1
  if ! printf '%s\n' "$2" > "$tmp" || ! mv -f "$tmp" "$file"; then
    rm -f "$tmp"
    return 1
  fi
}

mac_profile() {
  local file="$REPO_ROOT/.bench-profile"
  BENCH_PROFILE=full
  if [[ -e $file || -L $file ]]; then
    if [[ ! -f $file ]]; then echo "Cannot read profile from $file" >&2; return 1; fi
    BENCH_PROFILE=$(cat "$file") || return 1
    case $BENCH_PROFILE in
      full|thin) ;;
      *) echo "Invalid .bench-profile. Run ./install.sh --profile full or --profile thin." >&2; return 1 ;;
    esac
  fi
}

mac_brewfile() {
  if [[ $BENCH_PROFILE == thin ]]; then echo "$REPO_ROOT/macos/Brewfile.thin"
  else echo "$REPO_ROOT/macos/Brewfile"; fi
}

thin_mise_linked() {
  local dir="$REPO_ROOT/macos/thin/home/.config/mise"
  [[ $HOME/.config/mise/config.toml -ef $dir/config.toml &&
     $HOME/.config/mise/conf.d/platform-tools.toml -ef $dir/conf.d/platform-tools.toml ]]
}

thin_bun_packages() {
  printf '%s\n' @earendil-works/pi-coding-agent @openai/codex @googleworkspace/cli chrome-devtools-mcp mcp-remote
}

# Homebrew maps the running macOS major to a codename (its macos_version.rb
# SYMBOLS table). A macOS newer than the newest entry has no codename, so the
# bottle tag becomes "arm64_dunno" and every formulae.brew.sh JSON-API fetch
# 404s: brew upgrade/cleanup/leaves fail and retry in a loop. This lasts from a
# major macOS release until Homebrew ships support for it. Reading brew's own
# map (not a hardcoded ceiling) makes the guard self-clear the day brew updates.

# Newest macOS major Homebrew ships bottles for; empty when the map is unreadable.
brew_newest_macos() {
  local map; map="$(brew --repository 2>/dev/null)/Library/Homebrew/macos_version.rb"
  [[ -r "$map" ]] || return 0
  sed -n 's/^[[:space:]]*[a-z_]*:[[:space:]]*"\([0-9][0-9.]*\)".*/\1/p' "$map" \
    | cut -d. -f1 | sort -n | tail -1
}

# True unless the running macOS is newer than brew's newest supported major.
# An unreadable map or non-macOS host counts as supported: never wrongly block.
brew_bottles_supported() {
  local major newest
  major="$(sw_vers -productVersion 2>/dev/null)"; major="${major%%.*}"
  newest="$(brew_newest_macos)"
  [[ -z "$major" || -z "$newest" ]] && return 0
  (( major <= newest ))
}

brew_unsupported_notice() {
  local major; major="$(sw_vers -productVersion 2>/dev/null)"; major="${major%%.*}"
  warn "Homebrew has no bottles for macOS $major yet (newest: $(brew_newest_macos)) — skipping brew steps"
  skip "tag is arm64_dunno; formulae.brew.sh 404s until Homebrew ships macOS $major support"
}
# True when brew can run its steps; prints the notice when it is there without bottles.
brew_ready() { have brew || return 1; brew_bottles_supported && return 0; brew_unsupported_notice; return 1; }

# macos.sh sets these wallpapers: the Studio Display file on every Studio
# Display desktop, the MacBook file on all others.
# shellcheck disable=SC2034
WALLPAPER_MACBOOK="$REPO_ROOT/assets/wallpaper-macbook.png"
# shellcheck disable=SC2034
WALLPAPER_STUDIO="$REPO_ROOT/assets/wallpaper-studio-display.png"

# Checklist lines of $1 absent from directory $2. Shared by install.sh's fonts
# step and bench-doctor so the two reports can't drift. minimal: non-recursive
# ls, matching bench-export's docs/fonts.txt (basenames), so subfolders are invisible.
# shellcheck disable=SC2012
missing_fonts() { comm -23 <(sort "$1") <(ls "$2" 2>/dev/null | sort); }

# `dockutil --list` TSV -> one absolute path per line. Field 2 is a file:// URL
# natively but a plain path for entries dockutil itself wrote, so both forms
# must parse or an export-after-replay yields an empty snapshot. %XX-decode
# only the URL form: a plain path may contain a literal %. A leading $HOME
# (bench-export normalizes it so snapshots replay for any user) expands to
# the current user's home.
parse_dock() {
  awk -F'\t' '$2 ~ /^(file:\/\/|\/|\$HOME)/ { print $2 }' "$1" \
    | perl -pe 's{^file://}{} and s/%([0-9A-Fa-f]{2})/chr hex $1/ge; s{/$}{}; s{^\$HOME}{$ENV{HOME}}'
}
# `mysides list` ("Name -> URL") -> "name<TAB>url", $HOME token expanded (see
# parse_dock). Finder built-ins (iCloud, AirDrop: non-file URLs) are dropped;
# mysides cannot re-add them anyway.
parse_sidebar() {
  awk -F' -> ' -v home="$HOME" \
    'NF == 2 && $2 ~ /^file:\/\// { sub(/\$HOME/, home, $2); print $1 "\t" $2 }' "$1"
}
# Live-state reads shared by install.sh (replay) and bench-doctor (drift) so
# the two sides can't diverge on tool quirks (mysides stderr, /dev/stdin feed).
current_dock()    { dockutil --list | parse_dock /dev/stdin; }
current_sidebar() { mysides list 2>/dev/null | parse_sidebar /dev/stdin; }

# Mutating replay cores, driven by install.sh.
# Callers own the ask and the file-specific messaging; the helpers refuse
# empty input themselves as the last belt before a wipe.
apply_dock() {
  # Refuse empty input here too (callers also guard): an empty here-string
  # still iterates once, so the wipe below would run and nothing re-adds.
  [[ -n "$1" ]] || { warn "dock: empty snapshot — left untouched"; return 1; }
  dockutil --no-restart --remove all >/dev/null
  while IFS= read -r item; do
    if [[ ! -e "$item" ]]; then
      warn "dock: $item not on disk — skipped (install the app, re-run)"
    elif dockutil --no-restart --add "$item" >/dev/null 2>&1; then
      ok "dock: ${item##*/}"
    else
      warn "dock: adding $item failed"
    fi
  done <<<"$1"
  killall Dock 2>/dev/null || true
}
apply_sidebar() {
  [[ -n "$1" ]] || { warn "sidebar: empty snapshot — left untouched"; return 1; }
  # Replace-then-replay: mysides removes by name, one entry per call, so
  # per-URL diffing would delete the wrong twin when two favorites share a
  # name (the snapshot ships two "Downloads").
  current_sidebar | cut -f1 | while IFS= read -r name; do
    [[ -n "$name" ]] || continue
    mysides remove "$name" >/dev/null 2>&1 || warn "sidebar: removing $name failed"
  done
  while IFS=$'\t' read -r name url; do
    if mysides add "$name" "$url" >/dev/null 2>&1; then
      ok "sidebar: $name"
    else
      warn "sidebar: adding $name ($url) failed"
    fi
  done <<<"$1"
}

apply_moom() {
  # Quit first: Moom rewrites its prefs on exit and would clobber the import.
  osascript -e 'quit app "Moom Classic"' 2>/dev/null || true
  if defaults import com.manytricks.Moom "$1"; then
    ok "Moom settings imported — relaunch Moom Classic"
  else
    warn "Moom import failed"
  fi
}
