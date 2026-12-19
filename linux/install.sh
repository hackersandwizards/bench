#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=bin/_lib.sh
. "$(dirname "$0")/../bin/_lib.sh"

abort() { fail "$1" >&2; exit 1; }
usage() { echo 'Usage: ./install.sh [--git-name NAME --git-email EMAIL]'; }

name='' email=''
while (($#)); do
  case "$1" in
    --help) usage; exit 0 ;;
    --git-name|--git-email)
      [[ -n ${2:-} && $2 != --* ]] || abort "Missing value for $1"
      if [[ $1 == --git-name ]]; then name=$2; else email=$2; fi
      shift 2 ;;
    *) usage >&2; abort "Unknown option: $1" ;;
  esac
done

(( EUID != 0 )) || abort 'Run as your regular user with passwordless sudo for pacman.'
have pacman || abort 'Linux setup currently requires pacman (Arch or CachyOS). No changes made.'
cd "$HOME"
export GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never BUN_INSTALL="$HOME/.bun"
export PATH="$REPO_ROOT/bin:$HOME/.local/bin:$BUN_INSTALL/bin:$PATH"
exec </dev/null

step 'System packages'
mapfile -t packages < "$REPO_ROOT/linux/packages-arch.txt"
if pacman -T "${packages[@]}" >/dev/null; then
  ok 'System packages already installed'
else
  sudo -n pacman -Syu --needed --noconfirm "${packages[@]}" ||
    abort 'pacman failed; check the package output and passwordless sudo, then re-run.'
fi

step 'Google Chrome'
"$REPO_ROOT/linux/bin/bench-install-chrome"

step 'Stow and Git identity'
identity="$HOME/.gitconfig.local"
old_name=$(git config --file "$identity" --get user.name 2>/dev/null || :)
old_email=$(git config --file "$identity" --get user.email 2>/dev/null || :)
name=${name:-$old_name}
email=${email:-$old_email}
[[ -n $name && -n $email ]] || abort 'Supply --git-name and --git-email or set user.name and user.email in ~/.gitconfig.local.'

untracked=$(git -C "$REPO_ROOT" ls-files -o -- home linux/home)
[[ -z $untracked ]] || abort 'Move untracked files out of home/ and linux/home/ before running Stow.'
needs_stow=false
for package in home linux/home; do
  rels=$(stow_files "$package")
  [[ -n $rels ]] || abort "No tracked files in $package; run setup from a Git checkout."
  while IFS= read -r rel; do
    if ! [[ -L $HOME/$rel && $HOME/$rel -ef $REPO_ROOT/$package/$rel ]]; then needs_stow=true; fi
  done <<< "$rels"
done
if $needs_stow; then
  stow_home || abort 'Stow failed; move the conflicting local files aside and re-run.'
else
  ok 'Dotfiles already linked'
fi
if [[ $name != "$old_name" ]]; then git config --file "$identity" --replace-all user.name "$name"; fi
if [[ $email != "$old_email" ]]; then git config --file "$identity" --replace-all user.email "$email"; fi
git -C "$REPO_ROOT" config --local core.hooksPath .githooks
ok 'Git identity and repository hooks configured'

if [[ -d /run/systemd/system ]]; then
  step 'Disable the user Secret Service'
  /usr/bin/python -B "$REPO_ROOT/linux/services.py" --disable-secret-service
  step 'Disable the desktop portal GTK backend'
  /usr/bin/python -B "$REPO_ROOT/linux/services.py" --disable-desktop-portal
fi

step 'mise and Bun tools'
mise install
snapshot=$(parse_node "$REPO_ROOT/docs/buns.txt")
for entry in gws:@googleworkspace/cli codex:@openai/codex pi:@earendil-works/pi-coding-agent \
    mcp-remote:mcp-remote chrome-devtools-mcp:chrome-devtools-mcp; do
  cmd=${entry%%:*} package=${entry#*:}
  if [[ -x $BUN_INSTALL/bin/$cmd ]]; then
    ok "$cmd already installed"
  else
    grep -qxF "$package" <<< "$snapshot" || abort "Add $package to the Bun snapshot before installing."
    bun add -g "$package"
  fi
done
# The gws npm launcher otherwise downloads its binary on the first real command.
timeout 3m gws --version >/dev/null
/usr/bin/python -B "$REPO_ROOT/bin/_pi_extensions.py" --seed

install_vendor() {
  local cmd=$1 url=$2 interpreter=$3
  if have "$cmd"; then
    ok "$cmd already installed"
  else
    curl -fsSL --max-time 60 "$url" | timeout 10m "$interpreter" || abort "$cmd installer failed; see output above and re-run."
    have "$cmd" || abort "$cmd installer did not put $cmd on PATH."
  fi
}

step 'Native tools'
QONTO_INSTALL_DIR="$HOME/.local/bin" install_vendor qonto https://install.qonto.com/cli bash
install_vendor claude https://claude.ai/install.sh bash
install_vendor agy https://antigravity.google/cli/install.sh bash
for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile"; do
  if [[ -f $rc ]] && grep -qxF '# Added by Antigravity CLI installer' "$rc"; then
    sed -E -i --follow-symlinks -f "$REPO_ROOT/linux/agy-path.sed" "$rc"
  fi
done
install_vendor t3 https://t3.codes/install.sh sh
if [[ ! -f $ANTIDOTE_SH ]]; then
  timeout 3m git clone --depth=1 https://github.com/mattmc3/antidote.git "${ANTIDOTE_SH%/*}"
else
  ok 'Antidote already installed'
fi

step 'Shell startup'
quoted_repo=${REPO_ROOT//\'/\'\\\'\'}
# shellcheck disable=SC2016
# Arch's /etc/profile.d/perlbin.sh adds the directory holding shasum for login shells only.
profile_line='export PATH='"'$quoted_repo/bin'"':"$HOME/.local/bin:$HOME/.bun/bin:$HOME/.local/share/mise/shims:$PATH:/usr/bin/site_perl:/usr/bin/vendor_perl:/usr/bin/core_perl"'
# ~/.profile serves sh and bash logins; zsh reads only ~/.zshenv for `ssh host command`.
runtime_env() {
  local line
  for line in 'export NODE_DISABLE_COMPILE_CACHE=1 BUN_RUNTIME_TRANSPILER_CACHE_PATH=0' 'export QONTO_CLI_STORE_CLEARTEXT=1'; do
    grep -qxF -- "$line" "$1" || printf '%s\n' "$line" >> "$1"
  done
}
for profile in "$HOME/.profile" "${ZDOTDIR:-$HOME}/.zshenv"; do
  if ! grep -qxF -- "$profile_line" "$profile" 2>/dev/null; then
    # An earlier run's line for this checkout gives way to the current one.
    [[ -f $profile ]] && { grep -vF -- "export PATH='$quoted_repo/bin':" "$profile" || true; } > "$profile.bench-tmp" && mv "$profile.bench-tmp" "$profile"
    printf '\n%s\n' "$profile_line" >> "$profile"
  else
    ok "PATH already in $profile"
  fi
  runtime_env "$profile"
done
# Bash loads its first login file, so an existing one can hide ~/.profile.
# shellcheck disable=SC2016
bash_profile_line='case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) . "$HOME/.profile" ;; esac'
for profile in "$HOME/.bash_profile" "$HOME/.bash_login"; do
  [[ -f $profile ]] || continue
  grep -qxF -- "$bash_profile_line" "$profile" ||
    printf '\n%s\n' "$bash_profile_line" >> "$profile"
  runtime_env "$profile"
  break
done
zshrc="${ZDOTDIR:-$HOME}/.zshrc"
# CachyOS's default config loads oh-my-zsh and Powerlevel10k over init.zsh's prompt.
# Bundles copied from a Mac source its plugin paths; the next shell regenerates them.
rm -f "$REPO_ROOT/plugins.zsh" "$REPO_ROOT/plugins-post.zsh"
[[ -f $zshrc ]] && sed -i '\#^source /usr/share/cachyos-zsh-config/cachyos-config.zsh$#d' "$zshrc"
if ! grep -qF -- "$REPO_ROOT/init.zsh" "$zshrc" 2>/dev/null; then
  line="[[ ! -f '$quoted_repo/init.zsh' ]] || source '$quoted_repo/init.zsh'"
  grep -qxF -- "$line" "$zshrc" 2>/dev/null || printf '\n%s\n' "$line" >> "$zshrc"
fi
# Provision Codex shell_environment_policy.set (incl. QONTO_CLI_STORE_CLEARTEXT)
# even on Linux machines without T3 services in .bench-linux.
/usr/bin/python -B "$REPO_ROOT/linux/services.py" --codex-env

register_ssh_key() {
  local tool=$1 host=$2 endpoint=$3 keys body present
  if ! timeout 30s "$tool" auth status --hostname "$host" >/dev/null 2>&1; then
    skip "$tool is not signed in; re-run after login to register the SSH key"
    return
  fi
  if [[ ! -s $key.pub ]]; then
    warn "$tool: no public key next to the existing private key; register your public key manually"
    return
  fi
  read -r _ body _ < "$key.pub"
  if ! keys=$(timeout 60s "$tool" api --hostname "$host" --paginate "$endpoint"); then
    # gh's default login lacks the admin:public_key scope that lists and adds keys.
    warn "$tool could not list SSH keys on $host; grant key access (gh: gh auth refresh -h github.com -s admin:public_key) and re-run."
    return
  fi
  # shellcheck disable=SC2016
  present=$(jaq -s --arg body "$body" 'any(.[][]; (.key | split(" ")[1]) == $body)' <<< "$keys") ||
    abort "$tool returned an invalid SSH key list; check the CLI version and re-run."
  if [[ $present == true ]]; then
    ok "$tool already has the SSH key"
  else
    timeout 60s "$tool" ssh-key add "$key.pub" --title 'bench' ||
      abort "$tool could not register the SSH key on $host; check account permissions and re-run."
  fi
}

step 'SSH key'
install -d -m 700 "$HOME/.ssh/control"
key=
for candidate in "$HOME/.ssh/id_ed25519" "$HOME/.ssh"/id_*; do
  [[ -f $candidate && $candidate != *.pub && $candidate != *-cert && $candidate != *.bak ]] || continue
  key=$candidate
  break
done
if [[ -z $key ]]; then
  key="$HOME/.ssh/id_ed25519"
  [[ ! -e $key.pub && ! -L $key && ! -L $key.pub ]] || abort 'Resolve the existing SSH key path before generating a new key.'
  ssh-keygen -q -t ed25519 -N '' -C 'bench' -f "$key"
else
  ok 'Kept existing SSH key'
fi
(cd "$HOME"; GH_HOST=github.com register_ssh_key gh github.com user/keys)
(cd "$HOME"; GITLAB_HOST=gitlab.com register_ssh_key glab gitlab.com user/keys)

ok 'Linux tool setup complete'

settings="$REPO_ROOT/.bench-linux"
if [[ -f $settings ]]; then
  system=$(jaq -r '.system' "$settings")
  if [[ $system == true ]]; then
    step 'System policy'
    ssh-keygen -l -f "$HOME/.ssh/authorized_keys" >/dev/null ||
      abort 'Test an SSH login with a key in ~/.ssh/authorized_keys before enabling system policy.'
    jaq '.' "$settings" | sudo -n --preserve-env=SSH_CONNECTION,SSH_CLIENT \
      /usr/bin/python -I "$REPO_ROOT/linux/system.py"
  fi
  "$REPO_ROOT/linux/bin/bench-install-strata" --from-config < "$settings"
  /usr/bin/python -B "$REPO_ROOT/linux/services.py" < "$settings"
  /usr/bin/python -B "$REPO_ROOT/linux/hub.py" < "$settings"
fi

step 'Set up T3 maintenance schedules'
check_bench_schedules install
