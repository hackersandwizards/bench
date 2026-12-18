# delta takes two paths and no diff flags: any other call goes to diff itself.
diff() {
  if [[ -t 1 && $# -eq 2 && $1 != -* && $2 != -* ]] && (( $+commands[delta] )); then delta "$@"
  else command diff "$@"
  fi
}

fkill() {
  local pid
  pid=$(ps -ef | sed 1d | fzf -m | awk '{print $2}')
  [[ -n "$pid" ]] && echo "$pid" | xargs kill "-${1:-9}"
}

fview() {
  local f
  f=$(fzf --preview "$FZF_BAT_PREVIEW") && "${EDITOR:-vim}" "$f"
}

cdf() {
  local file
  file=$(fzf +m -q "$1") && cd "${file:h}"
}

_git_log_graph() {
  git log --graph --format='%C(auto)%h%d %s %C(white)%C(bold)%cr' --color=always "$@"
}

gs() {
  local fzf=(fzf --ansi --reverse --tiebreak=index --no-sort
    --preview 'f() { set -- $(echo -- "$@" | grep -o "[a-f0-9]\{7,\}"); [ $# -eq 0 ] || git show --name-only $1; }; f {}'
    --bind "ctrl-m:execute:
              (grep -o '[a-f0-9]\{7,\}' | head -1 |
              xargs -I % sh -c 'git show --color=always % | less -R') << 'FZF-EOF'
              {}
FZF-EOF")
  _git_log_graph --all "$@" | $fzf
}

gshow() {
  local fzf=(fzf --ansi --reverse --tiebreak=index --no-sort --bind=ctrl-s:toggle-sort
    --preview 'f() { set -- $(echo -- "$@" | grep -o "[a-f0-9]\{7,\}"); [ $# -eq 0 ] || git show --color=always $1; }; f {}')
  _git_log_graph "$@" | $fzf | grep -o "[a-f0-9]\{7,\}" | head -1
}

v() {
  local files
  files=$(grep '^>' ~/.viminfo | cut -c3- |
          while read -r line; do
            [ -f "${line/#\~/$HOME}" ] && echo "$line"
          done | fzf -m -q "$*" -1) && vim ${${(f)files}/#\~/$HOME}
}

if [[ $OSTYPE == linux* && -o interactive && -z ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
  gh() {
    if [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} || ${1:-} != auth || ${2:-} != (refresh|login) ]]; then
      command gh "$@"
      return
    fi

    local arg web= clipboard= skip=
    for arg in "${@:3}"; do
      if [[ -n $skip ]]; then skip=; continue; fi
      # The -w and -c booleans can be combined, including before a value-taking short flag.
      while [[ $arg == -[cw]* ]]; do
        case $arg in
          -c*) clipboard=1 ;;
          -w=*) web=${arg#-w=} ;;
          -w*) web=true ;;
        esac
        if [[ $arg == -?=* ]]; then break; fi
        arg=-${arg[3,-1]}
      done
      case $arg in
        --) break ;;
        --help) command gh "$@"; return ;;
        --(hostname|scopes|remove-scopes|git-protocol)|-[hsrp]) skip=1 ;;
        --web) web=true ;;
        --web=*) web=${arg#--web=} ;;
        --clipboard|--clipboard=*) clipboard=1 ;;
      esac
    done
    if [[ $2 == login && $web != (1|t|T|true|True|TRUE) ]]; then
      command gh "$@"
      return
    fi

    # Without a display, gh's clipboard library can still use Termux or WSL's paired tools.
    if [[ -z $clipboard ]] && ! (( ($+commands[termux-clipboard-get] && $+commands[termux-clipboard-set]) ||
                                    ($+commands[clip.exe] && $+commands[powershell.exe]) )); then
      set -- "$1" "$2" --clipboard=false "${@:3}"
    fi
    # gh resolves BROWSER after GH_BROWSER and its own browser config.
    if [[ -z ${GH_BROWSER:-}${BROWSER:-} ]]; then
      BROWSER=echo command gh "$@"
    else
      command gh "$@"
    fi
  }
fi

# Claude Desktop keeps a repository's .mcp.json servers off where its .claude/settings.local.json
# lists them, and brings its own connectors. A terminal session loads every .mcp.json server: the
# flag adds them as a separate source, which that list does not reach. It also skips the trust
# prompt for project servers. Subcommands (mcp, auth, agents ...) take no such flag. A claude that
# an agent starts from its Bash tool (CLAUDECODE is set there, Desktop sessions included) gets no
# flag either: the tool's shell carries this function, and a child session keeps to its settings.
claude() {
  if [[ -z $CLAUDECODE && ( $# -eq 0 || $1 == -* ) && -f .mcp.json ]]; then
    command claude --mcp-config .mcp.json "$@"
  else
    command claude "$@"
  fi
}
