# shellcheck shell=bash
check_thin_mac() {
  echo
  echo "=== Thin Mac ==="
  local cmd
  for cmd in bun node uv cswap yt-dlp pi codex gws chrome-devtools-mcp mcp-remote; do
    check "$cmd" command -v "$cmd"
  done
  if ! have brew; then
    warn "Homebrew missing — run ./install.sh"
  elif brew_ready; then
    if brew bundle check --file="$(mac_brewfile)"; then
      ok "Brewfile.thin satisfied"
    else
      warn "Brewfile.thin check failed — run ./install.sh"
    fi
  fi
}

check_mac_desktop() {
  echo
  echo "=== Config symlinks ==="
  # readlink-compare, not -L: a dangling or foreign-repo symlink must fail.
  check "ghostty config -> repo" test "$(readlink "$HOME/.config/ghostty/config.ghostty" 2>/dev/null)" = "$REPO_ROOT/ghostty/config.ghostty"

  echo
  echo "=== Fonts ==="
  # Ghostty's configured font (ghostty/config.ghostty); cask font-jetbrains-mono
  # and manual installs both land in ~/Library/Fonts.
  if compgen -G "$HOME/Library/Fonts/JetBrainsMono*" > /dev/null; then
    ok "JetBrains Mono installed (Ghostty font)"
  else
    warn "JetBrains Mono missing — Ghostty falls back (brew install --cask font-jetbrains-mono)"
  fi
  if [[ -s "$REPO_ROOT/docs/fonts.txt" ]]; then
    n=$(missing_fonts "$REPO_ROOT/docs/fonts.txt" "$HOME/Library/Fonts" | wc -l | tr -d ' ')
    if (( n == 0 )); then
      ok "all fonts from docs/fonts.txt present"
    else
      warn "$n fonts from docs/fonts.txt missing — restore manually from a backup"
    fi
  fi
}

check_mac_defaults() {
  local remedy="bench-export to keep it, install.sh to replay"
  if [[ $BENCH_PROFILE == thin ]]; then remedy="install.sh to replay"; fi
  echo
  echo "=== Applied outcomes (macos.sh + docs/ snapshots) ==="
  # minimal: one sentinel key stands in for the whole macos.sh run. Tap-to-click
  # is what a machine that never ran it visibly misses first.
  if [[ "$(defaults read com.apple.AppleMultitouchTrackpad Clicking 2>/dev/null)" == "1" ]]; then
    ok "tap-to-click enabled (macos.sh applied)"
  else
    warn "tap-to-click off — run ./macos.sh, then log out/restart"
  fi
  # No second sentinel for the same macos.sh run: the desktop picture is the one
  # macos.sh setting macOS itself keeps rewriting (a Photos wallpaper source swaps
  # the file underneath), so it warned every day about a state that is fine.
  # Stderr flows through on purpose: the script's own message (Full Disk Access,
  # Safari never launched, corrupt plist) is the diagnosis, not a guess here.
  if ! missing_favs=$("$REPO_ROOT/bin/safari-favorites" missing "$REPO_ROOT/docs/safari-favorites.txt"); then
    warn "cannot read Safari favorites (see message above)"
  elif [[ -z "$missing_favs" ]]; then
    ok "all snapshot favorites present in Safari"
  else
    warn "snapshot favorites missing from Safari — re-run install.sh:"
    printf '%s\n' "$missing_favs" | head -n 5 | indent
  fi
  # Dock is ordered (the layout IS the order); the sidebar is compared as a set.
  # The snapshot side keeps only on-disk apps: the replay skips missing ones by
  # design, so the check must promise no more than the replayer does.
  if have dockutil && [[ -s "$REPO_ROOT/docs/dock.txt" ]]; then
    snap_dock=$(parse_dock "$REPO_ROOT/docs/dock.txt" | while IFS= read -r p; do
      [[ -e "$p" ]] && printf '%s\n' "$p"
    done)
    if [[ "$snap_dock" == "$(current_dock)" ]]; then
      ok "Dock matches docs/dock.txt"
    else
      warn "Dock drifted from docs/dock.txt — $remedy"
    fi
  fi
  if have mysides && [[ -s "$REPO_ROOT/docs/finder-sidebar.txt" ]]; then
    if [[ "$(parse_sidebar "$REPO_ROOT/docs/finder-sidebar.txt" | sort)" == "$(current_sidebar | sort)" ]]; then
      ok "Finder sidebar matches docs/finder-sidebar.txt"
    else
      warn "Finder sidebar drifted from docs/finder-sidebar.txt — $remedy"
    fi
  fi
}
