#!/usr/bin/env bash
# macOS system defaults, opt-in. Run manually: ./macos.sh
# Re-runnable. Each `defaults write` is idempotent.
# Curated subset of mathiasbynens/dotfiles/.macos for macOS Tahoe (26).

set -u

# shellcheck source=bin/_lib.sh
. "$(dirname "$0")/../bin/_lib.sh"

step "Closing System Settings to avoid override conflicts"
osascript -e 'tell application "System Settings" to quit' 2>/dev/null || true

# ============================================================================
# Keyboard
# ============================================================================
defaults write NSGlobalDomain KeyRepeat -int 1
defaults write NSGlobalDomain InitialKeyRepeat -int 15
defaults write NSGlobalDomain ApplePressAndHoldEnabled -bool false
defaults write NSGlobalDomain NSAutomaticCapitalizationEnabled -bool false
defaults write NSGlobalDomain NSAutomaticDashSubstitutionEnabled -bool false
defaults write NSGlobalDomain NSAutomaticPeriodSubstitutionEnabled -bool false
defaults write NSGlobalDomain NSAutomaticQuoteSubstitutionEnabled -bool false
defaults write NSGlobalDomain NSAutomaticSpellingCorrectionEnabled -bool false
defaults write NSGlobalDomain AppleKeyboardUIMode -int 3

# ============================================================================
# Trackpad: tap to click everywhere (built-in, Bluetooth, login screen)
# ============================================================================
defaults write com.apple.AppleMultitouchTrackpad Clicking -bool true
defaults write com.apple.driver.AppleBluetoothMultitouch.trackpad Clicking -bool true
defaults write NSGlobalDomain com.apple.mouse.tapBehavior -int 1
defaults -currentHost write NSGlobalDomain com.apple.mouse.tapBehavior -int 1

# ============================================================================
# Cursor: disable shake-to-find-cursor magnification
# ============================================================================
defaults write NSGlobalDomain CGDisableCursorLocationMagnification -bool true

# ============================================================================
# Save / print panels: expanded by default
# Skip the disclosure-triangle click on every Cmd-S and Cmd-P. The "2"-suffixed keys
# cover apps built against the newer NSSavePanel/PMPrintPanel APIs.
# ============================================================================
defaults write NSGlobalDomain NSNavPanelExpandedStateForSaveMode -bool true
defaults write NSGlobalDomain NSNavPanelExpandedStateForSaveMode2 -bool true
defaults write NSGlobalDomain PMPrintingExpandedStateForPrint -bool true
defaults write NSGlobalDomain PMPrintingExpandedStateForPrint2 -bool true

# ============================================================================
# Crash reporter: quiet notification instead of blocking modal dialog
# ============================================================================
defaults write com.apple.CrashReporter DialogType none

# ============================================================================
# Finder
# ============================================================================
defaults write com.apple.finder AppleShowAllFiles -bool false
defaults write NSGlobalDomain AppleShowAllExtensions -bool true
defaults write com.apple.finder ShowStatusBar -bool false
defaults write com.apple.finder ShowPathbar -bool false
defaults write com.apple.finder _FXShowPosixPathInTitle -bool false
defaults write com.apple.finder _FXSortFoldersFirst -bool true
defaults write com.apple.finder FXDefaultSearchScope -string "SCcf"
defaults write com.apple.finder FXEnableExtensionChangeWarning -bool false
defaults write com.apple.finder FXPreferredViewStyle -string "Nlsv"
defaults write com.apple.finder WarnOnEmptyTrash -bool false
defaults write com.apple.finder ShowExternalHardDrivesOnDesktop -bool false
defaults write com.apple.finder ShowHardDrivesOnDesktop -bool false
defaults write com.apple.finder ShowRemovableMediaOnDesktop -bool false
defaults write com.apple.finder ShowMountedServersOnDesktop -bool false

# ============================================================================
# .DS_Store on network shares and USB drives
# (local disks have no official flag; the cleanup alias sweeps them after.)
# ============================================================================
defaults write com.apple.desktopservices DSDontWriteNetworkStores -bool true
defaults write com.apple.desktopservices DSDontWriteUSBStores -bool true

# ============================================================================
# Screenshots -> ~/Documents/Screenshots, PNG, with shadow
# ============================================================================
mkdir -p "$HOME/Documents/Screenshots"
defaults write com.apple.screencapture location -string "$HOME/Documents/Screenshots"
defaults write com.apple.screencapture type -string "png"
defaults write com.apple.screencapture disable-shadow -bool false

# ============================================================================
# Security, Firewall & Energy (thin client)
# ============================================================================
defaults write com.apple.screensaver askForPassword -int 1
defaults write com.apple.screensaver askForPasswordDelay -int 0
# Deliberate tradeoff: without the quarantine xattr, downloaded apps skip
# Gatekeeper's first-open assessment (notarization check) entirely; only
# baseline code-signature validation at exec remains.
defaults write com.apple.LaunchServices LSQuarantine -bool false
# Battery: no Power Nap or Wake-on-LAN. AC: allow Wake-on-LAN.
if sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate on --setallowsigned on >/dev/null \
    && sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setstealthmode on >/dev/null \
    && sudo pmset -b displaysleep 5 sleep 10 powernap 0 womp 0 \
    && sudo pmset -c displaysleep 15 sleep 30 womp 1; then
  ok "Firewall and Stealth Mode enabled; client sleep schedule set"
else
  warn "Could not apply Firewall or pmset settings (sudo required) — re-run ./macos.sh"
fi

# ============================================================================
# Spotlight: skip existing app caches and backup data
# ============================================================================
for unindexed in "$HOME/.t3" "$HOME/.cache/huggingface" "$HOME/Backups"; do
  if [[ -d $unindexed && ! -e $unindexed/.metadata_never_index ]]; then
    touch "$unindexed/.metadata_never_index"
  fi
done

# ============================================================================
# Software Updates: fully automatic
# ============================================================================
defaults write com.apple.SoftwareUpdate AutomaticCheckEnabled -bool true
defaults write com.apple.SoftwareUpdate AutomaticDownload -bool true
defaults write com.apple.SoftwareUpdate CriticalUpdateInstall -bool true
defaults write com.apple.SoftwareUpdate ConfigDataInstall -bool true
defaults write com.apple.SoftwareUpdate AutomaticallyInstallMacOSUpdates -bool true
defaults write com.apple.commerce AutoUpdate -bool true

# ============================================================================
# Dock
# ============================================================================
defaults write com.apple.dock autohide -bool true
defaults write com.apple.dock show-recents -bool false
defaults write com.apple.dock mru-spaces -bool false
defaults write com.apple.dock launchanim -bool false
defaults write com.apple.dock minimize-to-application -bool true
defaults write com.apple.dock show-process-indicators -bool true
defaults write com.apple.dock tilesize -int 48

# ============================================================================
# Activity Monitor: Dock icon shows the default application icon
# ============================================================================
defaults write com.apple.ActivityMonitor OpenMainWindow -bool true
defaults write com.apple.ActivityMonitor IconType -int 0
defaults write com.apple.ActivityMonitor SortColumn -string "CPUUsage"
defaults write com.apple.ActivityMonitor SortDirection -int 0

# ============================================================================
# Default apps: Zed edits text, Ghostty runs scripts
# .command/.tool need their UTI (com.apple.terminal.shell-script); the
# extension form does not stick.
# ============================================================================
if have duti; then
  if duti -s dev.zed.Zed public.plain-text all && duti -s dev.zed.Zed net.daringfireball.markdown all \
    && duti -s dev.zed.Zed public.json all && duti -s dev.zed.Zed public.yaml all && duti -s dev.zed.Zed .toml all; then
    ok "Zed set as default for txt/md/json/yaml/toml"
  else
    warn "duti could not make Zed the default editor — install Zed, then re-run"
  fi
  if duti -s com.mitchellh.ghostty public.shell-script all && duti -s com.mitchellh.ghostty com.apple.terminal.shell-script all; then
    ok "Ghostty set as default for .sh/.command/.tool"
  else
    warn "duti could not make Ghostty run scripts — install Ghostty, then re-run"
  fi
else
  warn "duti not installed — default apps unchanged (brew install duti, re-run)"
fi

# ============================================================================
# Desktop wallpaper
# Placement (Fill Screen) and "Show on all Spaces" are preserved from user
# prefs (no public Tahoe API forces them). Each file matches its display's
# native resolution (MacBook Pro 16" 3456x2234, Studio Display 5120x2880), so
# all placement modes render identically on this hardware.
# ============================================================================
if [[ -f "$WALLPAPER_MACBOOK" && -f "$WALLPAPER_STUDIO" ]]; then
  if osascript - "$WALLPAPER_MACBOOK" "$WALLPAPER_STUDIO" 2>/dev/null <<'APPLESCRIPT'
on run {macbook, studio}
  tell application "System Events"
    repeat with d in desktops
      if display name of d is "Studio Display" then
        set picture of d to studio
      else
        set picture of d to macbook
      end if
    end repeat
  end tell
end run
APPLESCRIPT
  then
    ok "Wallpaper set"
  else
    warn "Wallpaper set failed (may need login or System Events permission)"
  fi
else
  warn "Wallpaper missing at $WALLPAPER_MACBOOK or $WALLPAPER_STUDIO — skipping"
fi

# ============================================================================
# Time Machine + Image Capture
# ============================================================================
defaults write com.apple.TimeMachine DoNotOfferNewDisksForBackup -bool true
defaults write com.apple.ImageCapture disableHotPlug -bool true

# ============================================================================
# Restart affected processes
# ============================================================================
step "Restarting Finder, Dock, SystemUIServer"
killall Finder Dock SystemUIServer 2>/dev/null || true

ok "Done — some changes require logout/restart to fully take effect"
