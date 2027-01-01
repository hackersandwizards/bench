# shellcheck shell=bash
# shellcheck source-path=SCRIPTDIR
# shellcheck source=env.sh
. "$REPO_ROOT/macos/env.sh"
export PATH="$BENCH_BREW/opt/python@3.14/libexec/bin:$PATH"
# shellcheck disable=SC2034  # used by the installer, doctor and export
BENCH_BREWFILE="$REPO_ROOT/macos/Brewfile"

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
# ls, matching docs/fonts.txt (basenames), so subfolders are invisible.
# shellcheck disable=SC2012
missing_fonts() { comm -23 <(sort "$1") <(ls "$2" 2>/dev/null | sort); }

# Field 2 of dockutil --list is a file URL or a plain path after replay.
# Decode only URLs: a plain path may contain a literal %. Expand the
# snapshot's leading $HOME token for the current user.
parse_dock() {
  python3 -I - "$1" 3<&0 <<'PY'
import os
import sys
from urllib.parse import unquote_to_bytes

# The code heredoc uses stdin; fd 3 retains the piped dockutil snapshot.
with open(3 if sys.argv[1] == "/dev/stdin" else sys.argv[1], "rb") as snapshot:
    for line in snapshot:
        fields = line.rstrip(b"\n").split(b"\t")
        if len(fields) < 2:
            continue
        path = fields[1]
        if path.startswith(b"file://"):
            path = unquote_to_bytes(path[7:])
        elif not path.startswith((b"/", b"$HOME")):
            continue
        path = path.removesuffix(b"/")
        if path.startswith(b"$HOME"):
            path = os.environb[b"HOME"] + path[5:]
        sys.stdout.buffer.write(path + b"\n")
PY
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

# install.sh applies the whole baseline. --claude-defense adds only that provider.
# Returns 2 while a local T3 server runs, which would overwrite the file.
configure_t3_settings() (
  local defense_only=
  [[ ${1:-} != --claude-defense ]] || defense_only=1
  local dir="${T3CODE_HOME:-$HOME/.t3}/userdata"
  local settings="$dir/settings.json" bindings="$dir/keybindings.json"
  local baseline="$REPO_ROOT/linux/t3-settings.json"
  local shared_bindings="$REPO_ROOT/linux/t3-keybindings.json"
  local jaq_filter="$REPO_ROOT/bin/t3-claude-provider.jaq"
  [[ ! -L $settings && ! -L $bindings ]] || return 1
  umask 077
  mkdir -p "$dir" || return 1
  if pgrep -f 't3 (serve|__service-launcher)' >/dev/null 2>&1; then
    warn "Stop the local T3 server, then run this again to apply T3 settings"
    return 2
  fi
  local defense=
  if [[ -e $HOME/.claude-defense || -L $HOME/.claude-defense ]]; then
    defense=$("$REPO_ROOT/bin/_claude_defense_dir.sh") || return 1
  fi
  T3_CLAUDE_DEFENSE_DIR="$defense" T3_CLAUDE_DEFENSE_ONLY="$defense_only" python3 - "$settings" "$bindings" "$baseline" "$shared_bindings" "$jaq_filter" <<'PY'
import json, os, pathlib, subprocess, sys

defense_only = os.environ["T3_CLAUDE_DEFENSE_ONLY"]
settings_path, bindings_path, baseline_path, shared_bindings_path, jaq_filter = map(pathlib.Path, sys.argv[1:6])
current = json.loads(settings_path.read_text()) if settings_path.exists() else {}
merged = current
if not defense_only:
    baseline = json.loads(baseline_path.read_text())
    merged = {**current, **baseline}
    local_pi = (current.get("providerModelPreferences") or {}).get("pi", {})
    if "modelOrder" in local_pi:
        merged["providerModelPreferences"]["pi"]["modelOrder"] = local_pi["modelOrder"]
    instances = dict(current.get("providerInstances", {}))
    for name, label in {"pi": "Pi", "antigravity": "Antigravity"}.items():
        existing = instances.get(name, {})
        if not existing.get("enabled"):
            instances[name] = {"driver": name, "displayName": label, **existing, "enabled": True}
    merged["providerInstances"] = instances
merged = json.loads(subprocess.run(
    ["jaq", "-f", str(jaq_filter)],
    input=json.dumps(merged), text=True, capture_output=True, check=True,
).stdout)
if merged != current:
    tmp = settings_path.with_suffix(".json.bench-tmp")
    tmp.write_text(json.dumps(merged, indent=2) + "\n")
    tmp.replace(settings_path)
if defense_only:
    sys.exit()
shared_bindings = shared_bindings_path.read_text()
if not bindings_path.exists() or json.loads(bindings_path.read_text()) != json.loads(shared_bindings):
    tmp = bindings_path.with_suffix(".json.bench-tmp")
    tmp.write_text(shared_bindings)
    tmp.replace(bindings_path)
PY
)
