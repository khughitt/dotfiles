# Development workflow helpers.

# docker
function dty {
  docker exec -it "$1" /bin/bash
}

function up {
  # use the deploy compose file when the project has one
  local compose_args=()
  if [ -f compose.deploy.yml ]; then
    compose_args=(-f compose.deploy.yml)
  fi

  # if container specified, just build it
  if [ $# -gt 0 ]; then
    docker compose "${compose_args[@]}" up --build "$@"
  else
    # otherwise build everything
    docker compose "${compose_args[@]}" up --build
  fi
}

function down {
  # use the deploy compose file when the project has one
  local compose_args=()
  if [ -f compose.deploy.yml ]; then
    compose_args=(-f compose.deploy.yml)
  fi

  docker compose "${compose_args[@]}" down --remove-orphans
}

# find + basename -> fzf -> claude / codex
function _fdab_review {
  local client="$1" query="${2%.}" fname target

  fname=$(basename -- "$query")

  target=$(fd -Luu -- "$fname" |
    grep --color=never -- "$query" |
    fzf -1 --exact) || return

  if [[ -n "$target" ]]; then
    "$client" "Please review $target"
  fi
}

function fdabc  { _fdab_review codex "$@"; }
function fdabcc { _fdab_review claude "$@"; }

# task attachment -> fzf -> glow
function tdoc {
  local id="$1" task_json target file
  if [[ -z "$id" ]]; then
    print -u2 'usage: tdoc <task-id>'
    return 2
  fi

  task_json=$(tasks show "$id" --json) || return
  if [[ $(jq '.files // [] | length' <<<"$task_json") -eq 0 ]]; then
    print -u2 "tdoc: $id has no attachments"
    return 1
  fi

  target=$(jq -r '.files[].name' <<<"$task_json" | fzf -1 --exact) || return
  file=$(jq -r --arg name "$target" '.files[] | select(.name == $name) | .path' <<<"$task_json")

  echo "opening $file.."
  glow "$file"
}

# fzf confs
function C {
  local target
  target=$(fd . "$DOTFILES" -t f \
    --no-ignore-vcs \
    --exclude "tpm" --exclude "tmp" --exclude "tmux-*" --exclude "Extracted" \
    --exclude "*.xml" --exclude "*.png" --exclude "*.svg" --exclude "*.desktop" \
    --exclude "**/i18n/*.json" \
    --exclude "**/tests/**" \
    --exclude "zhuyin_data" \
    --exclude "dbus" \
    --exclude "node_modules" \
    --exclude "*.js" --exclude "*.mjs" \
    --exclude "cheatsheets" \
    --exclude "bin/*" \
    --exclude "*.pyc" --exclude "*.md" --exclude "kitty/themes/*.conf" \
    --exclude "plugged" --exclude "black")

  target=$(echo "$target" |
    grep --color='none' "$1" |
    fzf -1 --exact)

  if [[ -n "$target" ]]; then
    kitty @ set-window-title vim "$target"
    vim "$target"
  fi
}

# cheatsheets
function c {
  local target
  target=$(/bin/ls "$DOTFILES/cheatsheets/" |
    grep --color='none' "$1" |
    fzf -1 --exact --preview 'bat $DOTFILES/cheatsheets/{}' --preview-window up)

  if [[ -n "$target" ]]; then
    kitty @ set-window-title vim "$DOTFILES/cheatsheets/$target"
    vim "$DOTFILES/cheatsheets/$target"
  fi
}

# vim + rg
function vr {
  local files=("${(@f)$(rg -l "$1")}")
  [[ ${#files[@]} -gt 0 ]] && ${=EDITOR} "${files[@]}"
}
function vru {
  local files=("${(@f)$(rg -uuu --no-ignore-files -l "$1")}")
  [[ ${#files[@]} -gt 0 ]] && ${=EDITOR} "${files[@]}"
}

# vim + fzf
function vI {
  local target
  target=$(fd -t f \
    --exclude "*.svg" --exclude "*.png")

  target=$(echo "$target" |
    grep --color='none' "$1" |
    fzf -1 --exact)

  if [[ -n "$target" ]]; then
    kitty @ set-window-title vim "$target"
    vim "$target"
  fi
}

# pytest
function pyf {
  local files=("${(@f)$(fd "$1")}")
  [[ ${#files[@]} -gt 0 ]] && uv run pytest --no-cov "${files[@]}"
}

# create new vite + react proj
function vite_proj {
  local projname="$1"
  npm create vite@latest "$projname" -- --template react-ts

  cd "$projname"
  npm i

  # eslint
  sed -i "s/bundler/Node/" tsconfig.json

  npm install eslint eslint-plugin-react --save-dev

  # r3f & friends
  npm install three @types/three @react-three/fiber @react-three/drei

  # feb25; use r3f rc compat for now to support react 19
  # npm install three @types/three @react-three/fiber@rc \
  #   @react-three/drei@rc
  # @react-three/postprocessing leva

  # .glsl support
  npm i vite-plugin-glsl --save-dev
  sed -i "1 i import glsl from 'vite-plugin-glsl';" vite.config.ts
  sed -i "s/react()/react(), glsl()/" vite.config.ts
  sed -i '/compilerOptions/a \ \ \ \ "types": ["vite-plugin-glsl/ext"],' tsconfig.json

  echo "Finished!.."
  echo "---"
  echo "Manual step:"
  echo "dropbox_ignore node_modules"
}

# opencode / crush run the mid-tier models, so they pick tasks under a complexity
# envelope: `tasks ready`/`next`/`prime` hide work rated above TASKS_MAX_COMPLEXITY
# and unrated work. The default applies only when the variable is unset, so
# `TASKS_MAX_COMPLEXITY=high crush` raises it and `TASKS_MAX_COMPLEXITY= crush`
# lifts it for one session.
function opencode {
  TASKS_MAX_COMPLEXITY="${TASKS_MAX_COMPLEXITY-mid}" command opencode "$@"
}

# crush/crushrc sends OPENROUTER_API_KEY to the OpenRouter MCP server.
function crush {
  TASKS_MAX_COMPLEXITY="${TASKS_MAX_COMPLEXITY-mid}" with-key OPENROUTER_API_KEY -- crush "$@"
}
