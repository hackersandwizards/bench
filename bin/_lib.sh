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

file_mode() {
  if [[ $OSTYPE == darwin* ]]; then
    stat -L -f %Lp -- "$1"
  else
    stat -Lc %a -- "$1"
  fi
}

BENCH_PROFILE=full
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ $OSTYPE == darwin* ]]; then
  # shellcheck source=macos/lib.sh
  . "$REPO_ROOT/macos/lib.sh"
else
  # shellcheck source=linux/env.sh
  . "$REPO_ROOT/linux/env.sh"
fi
export PATH="$HOME/.local/share/mise/shims:$PATH"
export NPM_CONFIG_FUND=false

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

check_bench_schedules() {
  local mode=${1:-report} t3_home=${T3CODE_HOME:-$HOME/.t3}
  local db rows name status missing_schedules=() thread prompt
  db="$t3_home/userdata/statev2.sqlite"
  local remedy='check Settings > Scheduled tasks in T3 Code, then re-run install.sh'
  # T3 has no scheduled-task CLI. Read only the two statuses from the local server's WAL-aware store.
  if [[ ! -r $db ]] || ! rows=$(sqlite3 -batch -readonly -init /dev/null -list -separator '|' "$db" "
    WITH expected(name) AS (VALUES ('update-bench-daily'), ('cleanup-bench-weekly'))
    SELECT name, CASE MAX(enabled) WHEN 1 THEN 'present' WHEN 0 THEN 'disabled' ELSE 'missing' END
    FROM expected LEFT JOIN scheduled_tasks ON prompt GLOB ('Scheduled run ' || name || ':*')
    GROUP BY name ORDER BY name;" 2>/dev/null); then
    warn "Cannot check T3 maintenance schedules — $remedy"
    return
  fi
  while IFS='|' read -r name status; do
    case "$status" in
      present) ok "$name present" ;;
      disabled) warn "$name disabled — review it in T3 Code Settings > Scheduled tasks" ;;
      missing)
        if [[ $mode == install ]]; then skip "$name missing"
        else warn "$name missing — run install.sh to start schedule setup"; fi
        missing_schedules+=("$name") ;;
    esac
  done <<< "$rows"
  if [[ $mode != install ]] || (( ${#missing_schedules[@]} == 0 )); then return 0; fi

  local PATH="$PATH:$HOME/.t3/bin"
  if ! have t3; then
    warn "T3 CLI not installed — install T3 Code, then re-run install.sh"
    return
  fi
  if [[ ! -r $HOME/.claude/skills/schedules/SKILL.md ]]; then
    warn "Missing the schedules skill — sync the agent configuration, then re-run install.sh"
    return
  fi
  for name in "${missing_schedules[@]}"; do
    if [[ ! -r $HOME/.claude/schedules/$name.md ]]; then
      warn "Missing ~/.claude/schedules/$name.md — sync the agent configuration, then re-run install.sh"
      return
    fi
  done
  prompt="This run is unattended: nobody answers questions. Decide, and report what you decided.
Register the missing bench maintenance tasks on this T3 environment.
Missing: ${missing_schedules[*]}

Read ~/.claude/skills/schedules/SKILL.md and the named files under
~/.claude/schedules/. Use their cron in local time and the skill's exact
Scheduled run prompt format. Recheck the prompt prefixes before creating
anything. Use schedule_task only for listed tasks that are still absent.
Follow the skill's project checkout, fresh session and next-run checks.
Leave existing tasks (including disabled ones) unchanged. Do not run
either maintenance job. If setup is blocked, report why in this thread."
  # A fresh machine has no bench project yet; on one that has it, the add fails and changes nothing.
  t3 project add "$REPO_ROOT" --base-dir "$t3_home" </dev/null >/dev/null 2>&1 || true
  if thread=$(t3 thread start "$REPO_ROOT" - --base-dir "$t3_home" \
      --provider pi --model openai-codex/gpt-6.2-sol --option thinking=medium \
      --title 'Set up bench maintenance schedules' <<< "$prompt"); then
    ok "T3 schedule setup thread started: $thread"
  else
    warn "Could not start T3 schedule setup (T3's error above) — re-run install.sh once fixed"
  fi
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

hooks_path() {
  git -C "$REPO_ROOT" config core.hooksPath 2>/dev/null || echo "<unset>"
}

stow_platform() {
  if [[ $BENCH_PROFILE == thin ]]; then echo macos/thin
  elif [[ $OSTYPE == darwin* ]]; then echo macos
  else echo linux; fi
}

# One target-relative path per tracked file; omit Stow's ignore list.
stow_files() {
  local package="${1:-home}"
  set -- "$package" ":!$package/.stow-local-ignore"
  if [[ $BENCH_PROFILE == thin && $package == home ]]; then
    set -- "$@" ":!home/.config/mise/config.toml"
  fi
  git -C "$REPO_ROOT" ls-files -- "$@" | cut -c "$((${#package} + 2))-"
}

stow_home() {
  # A folded ~/.config would let tools write local files into the public repo.
  if [[ $BENCH_PROFILE == thin ]]; then
    set -- '--ignore=^\.config/mise/config\.toml$'
  fi
  stow --dir="$REPO_ROOT" --target="$HOME" --no-folding "$@" --restow home &&
    stow --dir="$REPO_ROOT/$(stow_platform)" --target="$HOME" --no-folding --restow home
}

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
