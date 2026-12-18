#!/usr/bin/env bash
# Interactive bootstrap for the bench. Re-runnable, idempotent.
set -u

# shellcheck source=bin/_lib.sh
. "$(dirname "$0")/../bin/_lib.sh"
cd "$REPO_ROOT" || exit 1
if (( $# )); then save_mac_profile "$@" || exit 1; fi
mac_profile || exit 1
BENCH_BREWFILE=$(mac_brewfile)

# Ledger for the end-of-run recap: every warn() also lands here (see _lib.sh).
# Exported so child scripts' warns (macos.sh) reach it too.
if WARN_LOG=$(mktemp); then trap 'rm -f "$WARN_LOG"' EXIT; else WARN_LOG=/dev/null; fi
export WARN_LOG


# Self-numbering step headers: adding or removing a step never renumbers the
# rest. Grep the file via REPO_ROOT, not $0: after the cd above a relative $0
# no longer resolves. bench-test asserts every istep call sits at column 0.
STEP_TOTAL=$(grep -c '^istep ' "$REPO_ROOT/macos/install.sh")
STEP_N=0
istep() { step "Step $((++STEP_N))/$STEP_TOTAL: $1"; }

backup() {
  local target="$1" bak up="$1" package="${2:-$REPO_ROOT/home}"
  # A dangling link on a parent folder, such as a folded Stow folder after a repo move, stops Stow too.
  while up=${up%/*}; [[ $up == "$HOME"/* ]]; do [[ -L $up && ! -e $up ]] && backup "$up"; done
  [[ -e "$target" || -L "$target" ]] || return 0
  # Already the repository's own file: a Stow link, or a file under a folded Stow directory.
  # Any other link, a dangling one included, is moved aside: Stow aborts the whole run on it.
  [[ "$target" -ef "$package/${target#"$HOME"/}" ]] && return 0
  bak="${target}.backup-$(date +%s)"
  mv "$target" "$bak"
  warn "backed up $target → $bak"
}

# Install each stdin line as a package: runs `"$@" <fields...>` per line, so a
# line may carry extra arguments.
# `< /dev/null` keeps a package manager that reads stdin from draining the loop.
# On failure the captured output is shown: a fresh-machine install needs the
# reason (missing toolchain, native-extension build error), not a bare "failed".
replay_globals() {
  local label="$1"; shift
  local -a fields
  local output
  while read -r -a fields; do
    [[ ${#fields[@]} -gt 0 ]] || continue
    if output=$("$@" "${fields[@]}" < /dev/null 2>&1); then
      ok "$label: ${fields[*]}"
    else
      warn "$label: ${fields[*]} failed"
      [[ -n "$output" ]] && printf '%s\n' "$output" | tail -n 8 | indent
    fi
  done
}

# parse_* docs/ snapshot parsers live in _lib.sh (sourced above) so they are
# sourceable and unit-tested by bench-test; replay_ecosystem calls them by name.

#   replay_ecosystem <tool> <docs-basename> <parser-fn> <install-cmd...>
replay_ecosystem() {
  local tool="$1" file="$2" parser="$3"; shift 3
  local doc="$REPO_ROOT/docs/$file"
  if have "$tool" && [[ -s "$doc" ]]; then
    "$parser" "$doc" | replay_globals "$tool" "$@"
  else
    skip "$tool globals — $tool missing or docs/$file empty"
  fi
}

istep "Install Homebrew packages from ${BENCH_BREWFILE##*/}"
if ! have brew; then
  if ask "Homebrew not installed. Install it now?"; then
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    # A failed curl leaves bash -c "" exiting 0; probe the binary instead.
    if [[ -x "$BENCH_BREW/bin/brew" ]]; then
      eval "$("$BENCH_BREW/bin/brew" shellenv)"
      ok "Homebrew installed"
    else
      warn "Homebrew install failed — remaining steps need it"
    fi
  else
    skip "Skipped — Homebrew required for remaining steps"
  fi
fi
# Homebrew loads only official or trusted taps by default and warns on the rest
# (trust state in ~/.homebrew/trust.json), so trust them even when bundle is skipped or
# declined. Parsed from the Brewfile's own `tap` lines, the single source of truth.
# brew trust is idempotent and works before the tap is tapped.
if have brew; then
  awk -F'"' '/^tap /{print $2}' "$BENCH_BREWFILE" | while read -r tap; do
    [[ -n "$tap" ]] || continue
    if brew trust --tap "$tap" >/dev/null 2>&1; then
      ok "Trusted tap: $tap"
    else
      warn "Could not trust tap: $tap"
    fi
  done
fi
if have brew && ! brew_ready; then
  skip "Skipped Brewfile install — bottles unavailable until Homebrew ships support"
elif have brew && ask "Run 'brew bundle' now?"; then
  # Cask pkg installers call sudo over and over, and macOS forgets the
  # credential after 5 idle minutes, so a long bundle re-prompts constantly.
  # Ask once, then refresh the timestamp in the background until the bundle
  # ends (sudo -n never prompts, and the loop dies with the script).
  keepalive=""
  if sudo -v; then
    ( while kill -0 $$ 2>/dev/null; do sudo -n -v 2>/dev/null; sleep 50; done ) &
    keepalive=$!
  fi
  # static.adguard.com drops TLS handshakes on some routes (RU CDN edge), so
  # the adguard cask download hangs. Pre-seed brew's cache from AdGuard's
  # adtidy.org mirror. Same file, and brew still verifies the cask's sha256.
  # Download lands in a temp file so a Ctrl-C can't poison the cache. Only
  # install needs this: `brew upgrade` skips auto_updates casks like adguard.
  # minimal: one hardcoded cask, generalize to a mirror map if a second cask
  # hits this, drop when the route heals.
  if grep -q '^cask "adguard"' "$BENCH_BREWFILE" \
      && adguard_cache=$(brew --cache --cask adguard 2>/dev/null) \
      && [[ "$adguard_cache" == *--* && ! -f "$adguard_cache" ]]; then
    mkdir -p "${adguard_cache%/*}"
    if curl -fLo "$adguard_cache.mirror" --connect-timeout 5 --retry 2 \
        --speed-limit 10240 --speed-time 30 \
        "https://static.adtidy.org/mac/release/${adguard_cache##*--}" \
        && mv "$adguard_cache.mirror" "$adguard_cache"; then
      ok "Pre-seeded adguard download from adtidy.org mirror"
    else
      rm -f "$adguard_cache.mirror"
      warn "adguard mirror download failed, brew bundle will retry the primary CDN"
    fi
  fi
  if brew bundle --file="$BENCH_BREWFILE"; then
    ok "Brewfile installed"
  else
    warn "brew bundle finished with failures — re-run this step after fixing them"
  fi
  # The later package installs run their own scripts: none gets a warm sudo.
  [[ -z $keepalive ]] || kill "$keepalive" 2>/dev/null
  sudo -k
else
  skip "Skipped Brewfile install"
fi

istep "Symlink home/ via Stow"
if ! have stow; then
  warn "stow not installed — run the Brewfile step first or 'brew install stow'"
elif ! rels=$(stow_files) || [[ -z $rels ]]; then
  warn "no files tracked under home/ — run install.sh from a git clone of this repository"
elif ask "Symlink dotfiles in home/ to \$HOME via stow?"; then
  while IFS= read -r rel; do
    backup "$HOME/$rel"
  done <<<"$rels"
  overlay="$(stow_platform)/home"
  while IFS= read -r rel; do
    backup "$HOME/$rel" "$REPO_ROOT/$overlay"
  done < <(stow_files "$overlay")
  mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
  mkdir -p "$HOME/.ssh/control" && chmod 700 "$HOME/.ssh/control"
  if stow_home; then
    ok "Stow symlinks applied"
  else
    warn "stow failed — resolve the conflict it names, then re-run this step"
  fi
else
  skip "Skipped stow"
fi

istep "Set Pi web search default"
pi_web_search="$HOME/.pi/agent/web-search.json"
pi_web_search_legacy="$HOME/.pi/web-search.json"
if [[ -e $pi_web_search || -L $pi_web_search || -e $pi_web_search_legacy || -L $pi_web_search_legacy ]]; then
  skip "Pi web search config already exists"
elif [[ -L $HOME/.pi || -L $HOME/.pi/agent ]]; then
  warn "Pi profile directory is a symlink — run /curator off in Pi to set the default there"
elif ask "Set Pi web searches to run without the Curator?"; then
  # pi-web-access also writes credentials here, so seed a private file rather than Stowing it.
  if (umask 077; set -C; mkdir -p "${pi_web_search%/*}" && printf '%s\n' '{"workflow":"none"}' > "$pi_web_search"); then
    ok "Pi search Curator off by default"
  else
    warn "Could not seed ~/.pi/agent/web-search.json — run /curator off in Pi"
  fi
else
  skip "Skipped Pi web search default"
fi

istep "Install mise tools"
if ! have mise; then
  warn "mise not installed — run the Brewfile step first"
elif [[ $BENCH_PROFILE == thin ]] && ! thin_mise_linked; then
  warn "Thin mise config not linked — run the Stow step first"
elif ask "Install the tools in ~/.config/mise/config.toml via mise?"; then
  if mise install; then ok "mise tools installed"; else warn "mise install finished with failures — re-run this step"; fi
else
  skip "Skipped mise tools"
fi

# ~/.gitconfig.local is untracked (per-machine), so there is no snapshot to
# diff against: show the live identity and let the user decide if it drifted.
# Writes go through `git config --file` so extra local sections survive.
istep "Personal git identity (~/.gitconfig.local)"
git_name=$(git config --file "$HOME/.gitconfig.local" user.name 2>/dev/null)
git_email=$(git config --file "$HOME/.gitconfig.local" user.email 2>/dev/null)
write_git_identity() {
  local name email
  read -rp "  Full name${git_name:+ [$git_name]}: " name
  read -rp "  Email${git_email:+ [$git_email]}: " email
  name="${name:-$git_name}" email="${email:-$git_email}"
  if [[ -z "$name" || -z "$email" ]]; then
    skip "Empty name or email — add the [user] block to ~/.gitconfig.local later"
    return
  fi
  if git config --file "$HOME/.gitconfig.local" user.name "$name" \
      && git config --file "$HOME/.gitconfig.local" user.email "$email"; then
    ok "Identity saved: $name <$email>"
  else
    warn "writing ~/.gitconfig.local failed (see error above) — fix the file and re-run"
  fi
}
if [[ -n "$git_name" && -n "$git_email" ]]; then
  if ask "Git identity: $git_name <$git_email>. Change it?" N; then
    write_git_identity
  else
    ok "Kept $git_name <$git_email>"
  fi
elif ask "Set git identity (user.name/email) in ~/.gitconfig.local?"; then
  write_git_identity
else
  skip "Skipped — git needs the [user] block in ~/.gitconfig.local"
fi

# home/.gitconfig routes git credentials through gh and glab: an
# unauthenticated CLI breaks every HTTPS clone/push.
istep "GitHub and GitLab CLI logins (gh / glab)"
if [[ $BENCH_PROFILE == thin ]]; then
  skip "Thin profile: no Git hosting CLIs"
else
  for cli in gh glab; do
    if ! have "$cli"; then
      warn "$cli not installed — run the Brewfile step first, then '$cli auth login'"
    elif "$cli" auth status >/dev/null 2>&1; then
      ok "$cli already authenticated"
    elif ask "Run '$cli auth login' now?"; then
      if "$cli" auth login; then
        ok "$cli authenticated"
      else
        warn "$cli auth login failed — run '$cli auth login' later"
      fi
    else
      skip "Skipped — run '$cli auth login' later"
    fi
  done
fi

# Right after the CLI logins: the https clones ride on gh/glab credentials.
istep "Clone default repos from docs/repos.txt into ~/dev + ~/opt"
repos_doc="$REPO_ROOT/docs/repos.txt"
if [[ $BENCH_PROFILE == thin ]]; then
  skip "Thin profile: no default checkouts"
elif [[ ! -s "$repos_doc" ]]; then
  warn "docs/repos.txt missing/empty — no default repos cloned"
elif ask "Create ~/dev + ~/opt and clone the missing default repos?"; then
  mkdir -p "$HOME/dev" "$HOME/opt"
  clone_repos "$repos_doc"
else
  skip "Skipped default repos"
fi

istep "Activate repo-local git hooks (betterleaks + shellcheck)"
if [[ "$(hooks_path)" == ".githooks" ]]; then
  ok "core.hooksPath already set to .githooks"
elif ask "Set core.hooksPath = .githooks for this repo?"; then
  git -C "$REPO_ROOT" config core.hooksPath .githooks
  ok "core.hooksPath set"
else
  skip "Skipped hook activation"
fi

istep "Source init.zsh from ~/.zshrc"
if grep -qF "$REPO_ROOT/init.zsh" "$HOME/.zshrc" 2>/dev/null; then
  ok "init.zsh already sourced in ~/.zshrc"
elif ask "Append source line to ~/.zshrc?"; then
  echo "[ -f \"$REPO_ROOT/init.zsh\" ] && source \"$REPO_ROOT/init.zsh\"" >> "$HOME/.zshrc"
  ok "Appended to ~/.zshrc"
else
  skip "Skipped ~/.zshrc append"
fi

istep "Ghostty config symlink"
ghostty_target="$HOME/.config/ghostty/config.ghostty"
# readlink-compare: a link left by a repo move dangles.
if [[ "$(readlink "$ghostty_target" 2>/dev/null)" == "$REPO_ROOT/ghostty/config.ghostty" ]]; then
  ok "Ghostty config already symlinked"
elif [[ ! -d "/Applications/Ghostty.app" ]]; then
  warn "Ghostty.app not found in /Applications — install it first (https://ghostty.org), then re-run"
elif ask "Symlink Ghostty config?"; then
  mkdir -p "$HOME/.config/ghostty"
  backup "$ghostty_target"
  ln -sf "$REPO_ROOT/ghostty/config.ghostty" "$ghostty_target"
  ok "Ghostty config symlinked"
else
  skip "Skipped Ghostty"
fi

istep "Install fonts (fonts/ + checklist from docs/fonts.txt)"
fonts_doc="$REPO_ROOT/docs/fonts.txt"
if ask "Copy fonts/ into ~/Library/Fonts?"; then
  mkdir -p "$HOME/Library/Fonts"
  # Per-file skip, not `cp -n` for the batch: BSD cp -n exits 1 whenever any
  # destination exists, which would make every re-run warn "copy failed" falsely.
  fonts_failed=0
  for f in "$REPO_ROOT"/fonts/*; do
    case $f in *.[oOtT][tT][fFcC]) ;; *) continue ;; esac   # not the licence text beside them
    [[ -e "$HOME/Library/Fonts/${f##*/}" ]] \
      || cp "$f" "$HOME/Library/Fonts/" \
      || { warn "fonts: ${f##*/} copy failed"; fonts_failed=1; }
  done
  (( fonts_failed )) || ok "fonts/ installed (existing files kept)"
else
  skip "Skipped fonts"
fi
# Report-only checklist: runs even when the copy is declined. On a re-run the
# missing-fonts report is the step's real value.
if [[ -s "$fonts_doc" ]]; then
  missing=$(missing_fonts "$fonts_doc" "$HOME/Library/Fonts")
  if [[ -n "$missing" ]]; then
    warn "fonts from docs/fonts.txt not installed — restore manually from a backup; first few:"
    printf '%s\n' "$missing" | head -n 5 | indent
  else
    ok "all fonts from docs/fonts.txt present"
  fi
else
  skip "docs/fonts.txt missing/empty — run bench-export on the old machine"
fi

istep "atuin history import"
if ! have atuin; then
  warn "atuin not installed — run the Brewfile step first"
elif [[ -f "$HOME/.local/share/atuin/history.db" ]]; then
  ok "atuin database already exists — skipping import"
elif ask "Import existing ~/.zsh_history into atuin?"; then
  if atuin import auto; then
    ok "atuin history imported"
  else
    warn "atuin import failed — run 'atuin import auto' manually later"
  fi
else
  skip "Skipped — run 'atuin import auto' manually later"
fi

# Generate plugins.zsh + plugins-post.zsh ahead of first interactive shell so
# the user doesn't pay the cold-cache cost (~5-10s of git clones + bundle
# compile) on first login. Mirrors init.zsh:_antidote_bundle.
# bench-update invalidates these caches by deleting them; this is the inverse.
istep "Pre-warm antidote plugin bundles"
if [[ ! -f "$ANTIDOTE_SH" ]]; then
  warn "antidote not at $ANTIDOTE_SH — run the Brewfile step first"
elif [[ -s "$REPO_ROOT/plugins.zsh" && -s "$REPO_ROOT/plugins-post.zsh" \
        && "$REPO_ROOT/plugins.zsh" -nt "$REPO_ROOT/plugins.txt" \
        && "$REPO_ROOT/plugins-post.zsh" -nt "$REPO_ROOT/plugins-post.txt" ]]; then
  ok "Antidote bundles already cached and up to date"
elif ask "Pre-warm antidote bundles now? (avoids slow first shell start)"; then
  if zsh -c "source '$ANTIDOTE_SH' &&
          antidote bundle < '$REPO_ROOT/plugins.txt' > '$REPO_ROOT/plugins.zsh' &&
          antidote bundle < '$REPO_ROOT/plugins-post.txt' > '$REPO_ROOT/plugins-post.zsh'"; then
    ok "Antidote bundles pre-warmed"
  else
    # A partial bundle would look current to init.zsh; without it the first shell retries.
    rm -f "$REPO_ROOT/plugins.zsh" "$REPO_ROOT/plugins-post.zsh"
    warn "Antidote pre-warm failed — the first shell retries it"
  fi
else
  skip "Skipped antidote pre-warm"
fi

# Apple ships zsh in /bin/zsh; brew ships its own.
# Both usually match major version, but switching ensures future zsh updates
# land via brew on the user's cadence rather than tied to macOS releases.
istep "Switch login shell to brew zsh"
BREW_ZSH="$BENCH_BREW/bin/zsh"
if [[ ! -x "$BREW_ZSH" ]]; then
  warn "$BREW_ZSH not found — run the Brewfile step first"
elif [[ "$SHELL" == "$BREW_ZSH" ]]; then
  ok "Login shell already $BREW_ZSH"
elif ask "Switch login shell from $SHELL to $BREW_ZSH?"; then
  if ! grep -qxF "$BREW_ZSH" /etc/shells; then
    echo "$BREW_ZSH" | sudo tee -a /etc/shells > /dev/null
  fi
  if chsh -s "$BREW_ZSH"; then
    ok "Login shell changed — open a new terminal to verify"
  else
    warn "chsh failed — run 'chsh -s $BREW_ZSH' by hand"
  fi
else
  skip "Skipped chsh"
fi

istep "Enable Touch ID for sudo"
pam=/etc/pam.d/sudo_local
tid='^auth[[:space:]]+sufficient[[:space:]]+pam_tid\.so'
if grep -qE "$tid" "$pam" 2>/dev/null; then
  ok "Touch ID for sudo already enabled"
elif [[ ! -f $pam && ! -f $pam.template ]]; then
  warn "$pam.template missing — needs macOS Sonoma or later"
elif ask "Enable Touch ID for sudo? (uses $pam — survives system updates)"; then
  # An existing file can hold pam_reattach or pam_watchid: add the line after them.
  if [[ -f $pam ]]; then
    # A last line without a newline would swallow the appended one.
    nl=''; [[ -z $(tail -c1 "$pam") ]] || nl=$'\n'
    printf '%sauth       sufficient     pam_tid.so\n' "$nl" | sudo tee -a "$pam" >/dev/null
  else
    sudo cp "$pam.template" "$pam" && sudo sed -i '' 's/^#auth/auth/' "$pam"
  fi
  if grep -qE "$tid" "$pam" 2>/dev/null; then
    ok "Touch ID enabled — your next 'sudo' will prompt for fingerprint"
  else
    warn "Touch ID for sudo not enabled — sudo was declined or $pam unchanged"
  fi
else
  skip "Skipped Touch ID for sudo"
fi

# Replay the package snapshots bench-export writes to docs/ (per-package
# failure handling lives in replay_globals above).
istep "Install language-ecosystem global CLIs (npm, bun, pip)"
if [[ $BENCH_PROFILE == thin ]]; then
  if ask "Install the five thin profile Bun globals?"; then
    thin_bun_packages | replay_globals bun bun add -g
  else
    skip "Skipped Bun globals"
  fi
elif ask "Install npm / bun / pip global CLIs from docs/ snapshots?"; then
  # The three managers come from brew bundle and mise, not installed here. The
  # replay only needs them on PATH; _lib.sh puts the mise shims and Homebrew's
  # Python first.
  replay_ecosystem npm   npms.txt  parse_node  npm install -g
  replay_ecosystem bun   buns.txt  parse_node  bun add -g
  replay_ecosystem pip   pip.txt   parse_pip   pip install
else
  skip "Skipped language-ecosystem globals"
fi

# Native installer, not npm/brew: it self-updates in place. Installs to
# ~/.local/bin, which exports.zsh already puts on PATH.
istep "Install Claude Code CLI"
if have claude || [[ -x "$HOME/.local/bin/claude" ]]; then
  ok "claude already installed"
elif ask "Install Claude Code (official installer)?"; then
  # No pipefail here, so `curl | bash` reports bash's exit (0 even when curl
  # fails and stdin is empty). Probe the installed artifact, not the pipe.
  curl -fsSL https://claude.ai/install.sh | bash
  if have claude || [[ -x "$HOME/.local/bin/claude" ]]; then
    ok "Claude Code installed"
  else
    warn "Claude Code install failed — re-run 'curl -fsSL https://claude.ai/install.sh | bash'"
  fi
else
  skip "Skipped Claude Code install"
fi

# Native installer, not brew: the Homebrew cask disables auto-update and lags
# behind upstream. Installs to ~/.local/bin, which exports.zsh already puts on PATH.
istep "Install Antigravity CLI"
if have agy || [[ -x "$HOME/.local/bin/agy" ]]; then
  ok "agy already installed"
elif ask "Install Antigravity CLI (official installer)?"; then
  curl -fsSL https://antigravity.google/cli/install.sh | bash
  if have agy || [[ -x "$HOME/.local/bin/agy" ]]; then
    ok "Antigravity CLI installed"
  else
    warn "Antigravity CLI install failed — re-run 'curl -fsSL https://antigravity.google/cli/install.sh | bash'"
  fi
else
  skip "Skipped Antigravity CLI install"
fi

# Merge-only: prepends snapshot entries missing from the favorites bar, never
# deletes or reorders existing ones. bin/safari-favorites owns the guarantees
# (Safari-quit re-check, Full Disk Access message, backup, atomic write).
istep "Merge Safari favorites from docs/safari-favorites.txt"
fav_doc="$REPO_ROOT/docs/safari-favorites.txt"
if [[ ! -s "$fav_doc" ]]; then
  skip "docs/safari-favorites.txt missing/empty — run bench-export on the old machine"
# Read-only probe before the prompts: bin/safari-favorites owns the diagnosis
# (no Full Disk Access, Safari never launched), so its stderr is the message.
elif ! "$REPO_ROOT/bin/safari-favorites" missing "$fav_doc" >/dev/null; then
  warn "Safari favorites: cannot read Safari bookmarks (see message above) — fix and re-run install.sh"
elif ask "Prepend missing snapshot favorites into Safari's favorites bar?"; then
  if pgrep -xq Safari && ask "Safari must be quit for the write to stick. Quit it now?"; then
    osascript -e 'quit app "Safari"'
    for _ in {1..10}; do pgrep -xq Safari || break; sleep 1; done
  fi
  if "$REPO_ROOT/bin/safari-favorites" merge "$fav_doc"; then
    ok "Safari favorites merged"
  else
    warn "Safari favorites merge failed (see message above) — fix and re-run install.sh"
  fi
else
  skip "Skipped Safari favorites"
fi

# Replace, don't merge: a fresh machine's Dock is all Apple defaults, and an
# append-only replay would keep them. The wipe is why this has its own ask.
istep "Apply Dock layout from docs/dock.txt"
dock_doc="$REPO_ROOT/docs/dock.txt"
if ! have dockutil; then
  warn "dockutil not installed — run the Brewfile step first"
elif [[ ! -s "$dock_doc" ]]; then
  skip "docs/dock.txt missing/empty — run bench-export on the old machine"
# Parse before the wipe: a snapshot that parses empty must never empty the Dock.
elif ! dock_items="$(parse_dock "$dock_doc")" || [[ -z "$dock_items" ]]; then
  warn "no entries parsed from docs/dock.txt — Dock left untouched"
elif ask "Replace the current Dock with the docs/dock.txt layout?"; then
  apply_dock "$dock_items"
  ok "Dock layout applied"
else
  skip "Skipped Dock layout"
fi

# Built-ins (AirDrop, Recents, iCloud) have non-file URLs and are never touched.
istep "Mirror Finder sidebar from docs/finder-sidebar.txt"
sidebar_doc="$REPO_ROOT/docs/finder-sidebar.txt"
# mysides left Homebrew (cask disabled 2025-10-13, upstream unmaintained), so
# install the last release pkg from GitHub, checksummed against the old cask.
if ! have mysides && ask "mysides missing (no longer in Homebrew). Install v1.0.1 pkg from GitHub?"; then
  # installer rejects a path without a .pkg extension, so name it inside a temp dir.
  mysides_dir=$(mktemp -d)
  mysides_pkg="$mysides_dir/mysides-1.0.1.pkg"
  if curl -fsSL -o "$mysides_pkg" \
        "https://github.com/mosen/mysides/releases/download/v1.0.1/mysides-1.0.1.pkg" \
      && echo "76946b8f7c5bf714125d75f1ada8140e034f05a9e288c73a7af445d76c2a5514  $mysides_pkg" \
        | shasum -a 256 -c - >/dev/null 2>&1 \
      && sudo installer -pkg "$mysides_pkg" -target /; then
    ok "mysides 1.0.1 installed"
  else
    warn "mysides pkg install failed (download, checksum, or installer — see above)"
  fi
  rm -rf "$mysides_dir"
fi
if ! have mysides; then
  warn "mysides not installed — Finder sidebar left untouched"
elif [[ ! -s "$sidebar_doc" ]]; then
  skip "docs/finder-sidebar.txt missing/empty — run bench-export on the old machine"
# Parse before the wipe: a snapshot that parses empty must never empty the sidebar.
elif ! sidebar_snap="$(parse_sidebar "$sidebar_doc")" || [[ -z "$sidebar_snap" ]]; then
  warn "no file:// entries parsed from docs/finder-sidebar.txt — sidebar left untouched"
elif ask "Mirror the Finder sidebar to the snapshot (replaces its file:// favorites)?"; then
  apply_sidebar "$sidebar_snap"
else
  skip "Skipped Finder sidebar"
fi

istep "Import Moom settings from docs/moom.plist"
moom_doc="$REPO_ROOT/docs/moom.plist"
if [[ ! -s "$moom_doc" ]]; then
  skip "docs/moom.plist missing/empty — run bench-export on the old machine"
elif ask "Import Moom settings? (overwrites the local Moom config)"; then
  apply_moom "$moom_doc"
else
  skip "Skipped Moom"
fi

# Wallpaper and the trackpad/keyboard/Finder/Dock defaults all live in
# macos.sh. Offering it as a real step (not a closing hint) is what gets it
# run on a fresh machine: "optional next steps" were skipped in practice.
istep "Apply macOS system defaults (macos.sh)"
if ask "Run ./macos.sh now? (keyboard, trackpad, Finder, Dock, wallpaper)"; then
  if "$REPO_ROOT/macos/macos.sh"; then
    ok "macos.sh applied — log out/restart for trackpad + keyboard changes"
  else
    warn "macos.sh exited with an error partway — re-run './macos.sh'"
  fi
else
  skip "Skipped — run './macos.sh' anytime later"
fi

istep "API keys in secrets.zsh (docs/secret-keys.txt)"
secrets_file="$REPO_ROOT/secrets.zsh"
keys_doc="$REPO_ROOT/docs/secret-keys.txt"
# 600 before any write: an unprivileged process could otherwise slurp live
# API keys during the window between first append and end of run. Also fixes
# perms on a hand-created secrets.zsh even when the key list is absent.
touch "$secrets_file"
chmod 600 "$secrets_file"
if [[ ! -s "$keys_doc" ]]; then
  warn "docs/secret-keys.txt missing/empty — no API keys prompted"
else
  # Keys on fd 3: stdin must stay free for ask() and the hidden value read.
  while IFS= read -r -u 3 key; do
    [[ -n "$key" && "$key" != \#* ]] || continue
    # Pre-check for the message; secret_line itself also fails closed.
    if ! valid_key_name "$key"; then
      warn "invalid key name in docs/secret-keys.txt, skipped: $key"
      continue
    fi
    if grep -q "^export $key=" "$secrets_file" 2>/dev/null; then
      ok "$key already in secrets.zsh"
    elif ask "Set $key in secrets.zsh now?"; then
      read -rsp "  $key (input hidden): " secret_val; echo
      if [[ -n "$secret_val" ]]; then
        secret_line "$key" "$secret_val" >> "$secrets_file"
        ok "$key written to secrets.zsh"
      else
        skip "Empty input — add 'export $key=...' to secrets.zsh later"
      fi
    else
      skip "Skipped — add 'export $key=...' to secrets.zsh later"
    fi
  done 3< "$keys_doc"
fi

istep "Set up CalCopy for iCloud calendar corrections"
if "$REPO_ROOT/bin/calcopy" status >/dev/null 2>&1; then
  skip "CalCopy already has full calendar access"
elif ask "Build CalCopy if needed and request full calendar access?"; then
  if "$REPO_ROOT/bin/calcopy" ask; then
    ok "CalCopy has full calendar access"
  else
    warn "CalCopy setup failed — see the message above"
  fi
else
  skip "Skipped CalCopy — run 'calcopy ask' later"
fi

istep "Configure Claude Code in T3"
configure_t3_claude() (
  local settings="${T3CODE_HOME:-$HOME/.t3}/userdata/settings.json" tmp
  [[ ! -L $settings ]] || return 1
  umask 077
  mkdir -p "${settings%/*}" || return 1
  tmp=$(mktemp "$settings.bench-XXXXXX") || return 1
  trap 'rm -f -- "$tmp"' EXIT
  if [[ -f $settings ]]; then
    jaq -f "$REPO_ROOT/bin/t3-claude-provider.jaq" "$settings" > "$tmp" 2>/dev/null || return 1
    # shellcheck disable=SC2016
    if jaq -e --slurpfile merged "$tmp" '. == $merged[0]' "$settings" >/dev/null 2>&1; then return 0; fi
  else
    printf '{}\n' | jaq -f "$REPO_ROOT/bin/t3-claude-provider.jaq" > "$tmp" || return 1
  fi
  if pgrep -ix 'T3|T3 Code|t3code' >/dev/null; then
    warn "Quit T3 Code before re-running the installer to apply Claude Code settings"
    return 0
  fi
  mv -f -- "$tmp" "$settings"
)
configure_t3_claude || warn "Could not configure Claude Code in T3"

istep "Set up T3 maintenance schedules"
if [[ $BENCH_PROFILE == thin ]]; then
  skip "Thin profile: T3 runs on demand"
else
  check_bench_schedules install
fi

step "Optional next steps"
echo "  • Run 'bench-doctor' to verify the install"
if [[ $BENCH_PROFILE == thin ]]; then
  echo "  • Run 'bench-export' to check Brewfile.thin without writing snapshots"
else
  echo "  • Run 'bench-export' to check the Brewfile and refresh the docs/ snapshots"
fi
echo "  • Add API keys to '$REPO_ROOT/secrets.zsh' (kept chmod 600, gitignored)"

if [[ -s "$WARN_LOG" ]]; then
  step "Recap: $(grep -c . "$WARN_LOG") warning(s) need attention"
  indent < "$WARN_LOG"
fi

step "Done"
echo "Open a new terminal or run 'exec zsh' to load the new config."
