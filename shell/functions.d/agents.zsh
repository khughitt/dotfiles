# Route harness commands through the host's configured agent slice when enabled.
# Claude, Codex and agy on a terminal run behind tint where it is installed, so task ids
# show in their project's colour; piped or redirected runs, and hosts without tint, start
# the harness directly.
function _agent_session {
  local tool=$1 arg
  local -a front=()
  shift
  local config_home=${XDG_CONFIG_HOME-}
  [[ $config_home == /* ]] || config_home=$HOME/.config
  local route=$config_home/tasks/records-route
  if [[ -e $route.enrolled || -L $route.enrolled || -e $route.toml || -L $route.toml ]]; then
    command ops-policy route-session "$PWD" "$tool" "$@" || return $?
  fi
  if [[ $tool == (claude|codex|agy) && -t 0 && -t 1 ]] && (( $+commands[tint] )); then
    front=(tint --)
  fi
  # crush/crushrc sends this key to the OpenRouter MCP server. It is read here, inside
  # the scope, so that neither the policy check nor host-budget holds it.
  if [[ $tool == crush ]]; then
    front=(with-key OPENROUTER_API_KEY --)
  fi
  case ${HOSTKIT_AGENT_SESSIONS-} in
    (''|0) command "${front[@]}" "$tool" "$@" ;;
    (1)
      if [[ $tool == codex ]]; then
        local no_daemon=0
        for arg in "$@"; do
          [[ $arg == -- ]] && break
          if [[ $arg == --no-daemon ]]; then
            no_daemon=1
            break
          fi
        done
        (( no_daemon )) || set -- --no-daemon "$@"
      fi
      command host-budget session -- "${front[@]}" "$tool" "$@"
      ;;
    (*)
      print -u2 -- 'HOSTKIT_AGENT_SESSIONS must be 0 or 1'
      return 2
      ;;
  esac
}

function claude   { _agent_session claude "$@"; }
function codex    { _agent_session codex "$@"; }
function agy      { _agent_session agy "$@"; }
function pi       { _agent_session pi "$@"; }

# opencode / crush run the mid-tier models, so they pick tasks under a complexity
# envelope: `tasks ready`/`next`/`prime` hide work rated above TASKS_MAX_COMPLEXITY
# and unrated work. The default applies only when the variable is unset, so
# `TASKS_MAX_COMPLEXITY=high crush` raises it and `TASKS_MAX_COMPLEXITY= crush`
# lifts it for one session.
function opencode { TASKS_MAX_COMPLEXITY="${TASKS_MAX_COMPLEXITY-mid}" _agent_session opencode "$@"; }
function crush    { TASKS_MAX_COMPLEXITY="${TASKS_MAX_COMPLEXITY-mid}" _agent_session crush "$@"; }
