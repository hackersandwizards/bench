# shellcheck shell=bash
# Shared helpers for bench-* and install.sh. Source via:
#   . "$(dirname "$0")/_lib.sh"

step() { printf '\n\033[1;36m▸ %s\033[0m\n' "$1"; }
ok()   { printf '\033[32m✓\033[0m %s\n' "$1"; }
# A file, not an array: warns from piped subshells and child scripts
# (macos.sh) must reach install.sh's end-of-run recap.
warn() {
  if [[ -n "${maintenance_warned+x}" ]]; then maintenance_warned=1; fi
  printf '\033[33m⚠\033[0m %s\n' "$1"
  printf '%s\n' "$1" >> "${WARN_LOG:-/dev/null}"
}
fail() { printf '\033[31m✗\033[0m %s\n' "$1"; }
skip() { printf '\033[2m·\033[0m %s\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }
indent() { sed 's/^/    /'; }

# Scripts must not fall back to Apple's Ruby or bypass Homebrew's Python tools.
export PATH="$HOME/.local/share/mise/shims:/opt/homebrew/opt/python@3.14/libexec/bin:$PATH"

check() {
  local label="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$label"; else fail "$label"; fi
}

ask() {
  local prompt="$1" default="${2:-Y}" reply hint
  if [[ "$default" == "Y" ]]; then hint="[Y/n]"; else hint="[y/N]"; fi
  # EOF (no TTY) declines: a piped/unattended run must never auto-confirm.
  read -rp "$prompt $hint " reply || return 1
  reply="${reply:-$default}"
  [[ "$reply" =~ ^[Yy]$ ]]
}

maintenance_log=
maintenance_output() {
  case "${BENCH_OUTPUT:-auto}" in
    auto) [[ -t 1 ]] || return 0 ;;
    quiet) ;;
    stream) return 0 ;;
    *) warn "Unknown BENCH_OUTPUT=$BENCH_OUTPUT; streaming output"; return 0 ;;
  esac
  local dir="$REPO_ROOT/.bench-logs"
  # One log per command, overwritten by its next run.
  if mkdir -p "$dir" && : > "$dir/$1.log"; then
    maintenance_log="$dir/$1.log"
    trap 'printf "\nLog: %s\n" "$maintenance_log"' EXIT
  else
    warn "Cannot create a maintenance log; streaming output"
  fi
}

maintenance_step() {
  local label="$1" kind="$2" started=$SECONDS first_byte elapsed status=0 maintenance_warned=0
  shift 2
  step "$label" >> "$maintenance_log"
  first_byte=$(wc -c < "$maintenance_log")
  if "$@" >> "$maintenance_log" 2>&1; then :; else status=$?; fi
  elapsed="($((SECONDS - started))s)"
  if (( status )); then
    warn "$label failed (continuing) $elapsed"
  elif (( maintenance_warned )); then
    # The report below already contains the warning and recorded it in WARN_LOG.
    printf '\033[33m⚠\033[0m %s %s\n' "$label" "$elapsed"
  else
    ok "$label $elapsed"
  fi
  if [[ "$kind" == report ]]; then
    tail -c "+$((first_byte + 1))" "$maintenance_log"
  elif (( status )); then
    tail -c "+$((first_byte + 1))" "$maintenance_log" | tail -n 12 | indent
  fi
}

run() {
  local label="$1"; shift
  if [[ -n "$maintenance_log" ]]; then maintenance_step "$label" tool "$@"; return; fi
  step "$label"
  if "$@"; then ok "$label"; else warn "$label failed (continuing)"; fi
}

maintenance_report() {
  local label="$1"; shift
  if [[ -n "$maintenance_log" ]]; then maintenance_step "$label" report "$@"; return; fi
  step "$label"
  "$@"
}

# Guards the docs/secret-keys.txt trust boundary: key names land unquoted in
# `export KEY=` lines that exports.zsh sources on every shell start.
valid_key_name() { [[ "$1" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; }

# One sourceable `export KEY='value'` line. Single quotes so $ ` \ never
# expand; the replacement rides a variable because bash 3.2 mangles
# backslashes written literally in ${var//pat/rep} (bash 4.3 change).
# Fails closed on an invalid key name; callers pre-check for the UX message.
secret_line() {
  valid_key_name "$1" || return 1
  local q="'\\''"
  printf "export %s='%s'\n" "$1" "${2//\'/$q}"
}

# Homebrew's Python is externally-managed (PEP 668); pip refuses to install into
# it without this. install.sh's replay and bench-update's upgrades run pip under
# bash, and on a fresh machine ~/.zshrc has not yet sourced exports.zsh, so set
# it here, the one file every script sources. Mirrors exports.zsh (interactive).
export PIP_BREAK_SYSTEM_PACKAGES=1
export NPM_CONFIG_PREFIX=/opt/homebrew
export NPM_CONFIG_FUND=false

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

# shellcheck disable=SC2034  # consumed by bench-* and install.sh
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# macos.sh sets these wallpapers: the Studio Display file on every Studio
# Display desktop, the MacBook file on all others.
# shellcheck disable=SC2034
WALLPAPER_MACBOOK="$REPO_ROOT/assets/wallpaper-macbook.png"
# shellcheck disable=SC2034
WALLPAPER_STUDIO="$REPO_ROOT/assets/wallpaper-studio-display.png"

hooks_path() {
  git -C "$REPO_ROOT" config core.hooksPath 2>/dev/null || echo "<unset>"
}

# shellcheck disable=SC2034  # consumed by bench-update / bench-doctor
ANTIDOTE_SH="/opt/homebrew/opt/antidote/share/antidote/antidote.zsh"

# Every file tracked under home/ but Stow's own ignore list, relative to $HOME,
# one per line. Empty outside a git clone.
stow_files() { git -C "$REPO_ROOT" ls-files -- home ':!home/.stow-local-ignore' 2>/dev/null | sed 's|^home/||'; }

# Checklist lines of $1 absent from directory $2. Shared by install.sh's fonts
# step and bench-doctor so the two reports can't drift. minimal: non-recursive
# ls, matching bench-export's docs/fonts.txt (basenames), so subfolders are invisible.
# shellcheck disable=SC2012
missing_fonts() { comm -23 <(sort "$1") <(ls "$2" 2>/dev/null | sort); }

# docs/ snapshot parsers: each reads a snapshot file ($1) and emits one package
# per line; the output feeds install.sh's replay_globals. Sourced from here so
# they are unit-testable (see bench-test).
parse_pip()   { awk -F'==' '/==/ { print $1 }' "$1"; }
# Drop `npm` itself: reinstalling the package manager is a no-op.
parse_node()  { awk 'NF && $NF ~ /@/ { n=$NF; sub(/@[^@]*$/, "", n); if (n != "npm") print n }' "$1"; }

pip_managed_freeze() {
  python3 -c 'import importlib.metadata as m
rows = {(d.metadata["Name"], d.version) for d in m.distributions()
        if d.metadata["Name"] and d.read_text("RECORD") is not None}
for name, version in sorted(rows, key=lambda row: row[0].lower()):
    print(f"{name}=={version}")'
}

pip_managed_names() { pip_managed_freeze | sed 's/==.*//'; }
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
# docs/repos.txt ("<target-rel-$HOME> <url>", # comments) -> "target url" lines.
parse_repos() { awk 'NF == 2 && $1 !~ /^#/ { print $1, $2 }' "$1"; }
# A remote URL reduced to host/path, so the ssh and https forms of one repo
# compare equal. The URL is a repo's identity when its checkout has moved.
repo_slug() {
  # A port exists only behind a scheme: in git@host:123/repo the digits are the owner.
  printf '%s' "$1" | sed -e 's|^[a-z+]*://\([^@/]*@\)\{0,1\}\([^/:]*\)\(:[0-9]*\)\{0,1\}/|\2/|' \
                         -e 's|^[^@/]*@||' -e 's|^\([^/:]*\):|\1/|' -e 's|\.git$||'
}
# The current URL of a repo renamed on its host. Both GitHub and GitLab keep
# serving the old name, so nothing local notices: git ls-remote answers the old
# URL without a redirect, and these repos are private, so an anonymous HTTP probe
# only sees a 404 or a login page. The authenticated host API is the one thing
# that names the new repo. Anything unresolvable — another host, CLI missing or
# logged out, offline — returns the input unchanged, which is what every caller
# already assumed.
canonical_url() {
  local slug host path now=
  slug=$(repo_slug "$1"); host=${slug%%/*}; path=${slug#*/}
  case "$host" in
    # gh prints an error body on stdout, so only its exit status says it answered.
    github.com) have gh && now=$(gh api "repos/$path" --jq .full_name 2>/dev/null) || now= ;;
    gitlab.com) have glab && have jaq &&
      now=$(glab api "projects/${path//\//%2F}" 2>/dev/null | jaq -r '.path_with_namespace // empty') ;;
  esac
  [[ -n "$now" ]] && printf 'https://%s/%s.git' "$host" "$now" || printf '%s' "$1"
}
# Where a repos.txt URL is actually cloned, one path per line relative to $HOME.
# A repo's identity is its remote; the path is only where it last sat. Callers
# get every match rather than the first, because rewriting an entry to one of
# several copies picks a winner nobody chose.
find_clone() {  # find_clone <url> [retried] -> paths, or non-zero when none
  local want d hits now
  have fd || return 1
  want=$(repo_slug "$1")
  hits=$(while read -r d; do
    d=${d%/}; d=${d%/.git}
    [[ "$(repo_slug "$(git -C "$d" remote get-url origin 2>/dev/null)")" == "$want" ]] || continue
    printf '%s\n' "${d#"$HOME"/}"
  # -I: a clone inside a directory its parent repo ignores is still a clone.
  done < <(fd -H -I -t d -d 6 '^\.git$' "$HOME/dev" "$HOME/opt" 2>/dev/null))
  [[ -n "$hits" ]] && { printf '%s' "$hits"; return 0; }
  # No clone carries this URL. A rename on the host leaves docs/repos.txt on the
  # old name while the clone already carries the new one, so ask the host once
  # and look again — the second argument is what stops that from recurring.
  [[ -z "${2:-}" ]] || return 1
  now=$(canonical_url "$1")
  [[ "$now" != "$1" ]] && find_clone "$now" retried
}
# Repoint one repos.txt entry, matching target and URL as a pair so a comment or
# an entry sharing either field alone is never touched. Non-zero without writing
# unless exactly one line matched: a caller that reported a correction it never
# made is worse than one that reports it could not make it.
repos_repoint() {  # repos_repoint <file> <target> <url> <new-target> <new-url>
  local out
  [[ "$4$5" != *[[:space:]]* ]] || return 1   # parse_repos would drop a line of three fields
  out=$(awk -v t="$2" -v u="$3" -v nt="$4" -v nu="$5" \
    '$1 == t && $2 == u { $1 = nt; $2 = nu; n++ } { print } END { exit n == 1 ? 0 : 1 }' "$1") || return 1
  printf '%s\n' "$out" > "$1"
}
# Existing clones are left untouched, never pulled: local work must not be
# touched by a replay.
clone_repos() {
  local target url output
  while read -r target url; do
    # repos.txt is a trust boundary (PR-able): keep targets under ~/dev and ~/opt,
    # the folders the install prompt names, and `--` stops a crafted URL from
    # becoming a git option (--upload-pack runs).
    if [[ "$target" != dev/* && "$target" != opt/* || "$target" == *..* ]]; then
      warn "repo: refusing target outside ~/dev and ~/opt: $target"
    elif [[ -d "$HOME/$target/.git" ]]; then
      ok "repo: $target already cloned"
    # GIT_TERMINAL_PROMPT=0: without gh/glab credentials git would stop and ask
    # for a username mid-run. Fail fast into the warn instead.
    elif output=$(GIT_TERMINAL_PROMPT=0 git clone -q -- "$url" "$HOME/$target" 2>&1); then
      ok "repo: $target"
    else
      warn "repo: cloning $target failed — check gh/glab auth, re-run"
      [[ -n "$output" ]] && printf '%s\n' "$output" | tail -n 3 | indent
    fi
  done < <(parse_repos "$1")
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
