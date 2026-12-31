#!/usr/bin/env zsh
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/suite/zsh_runner.zsh"
# one source of truth for the generated-output list that setup.sh links and
# dotfiles-health verifies; the tests assert against the same data
source "${repo_root}/lib/dotfiles-setup-data.bash"

real_hostkit_src="${HOSTKIT_SRC:-}"
if [[ -z "$real_hostkit_src" ]] && (( $+commands[tasks] )); then
  real_hostkit_src=$(tasks resolve hostkit --json | python3 -c '
import json, sys
result, = json.load(sys.stdin)["results"]
if result["status"] == "resolved":
    print(result["root"])
')
fi

assert_isolated_git_repo() {
  local repo="$1" label="$2"
  shift 2
  local expected="${repo:A}"
  [[ "$("$@" git -C "$repo" rev-parse --show-toplevel)" == "$expected" ]] || \
    fail "${label} git top-level escaped"
  [[ "$("$@" git -C "$repo" rev-parse --absolute-git-dir)" == "${expected}/.git" ]] || \
    fail "${label} git directory escaped"
  [[ "$("$@" git -C "$repo" rev-parse --path-format=absolute --git-path index)" == "${expected}/.git/index" ]] || \
    fail "${label} git index escaped"
}

test_fixture_git_guard_rejects_escaped_index() {
  local tmp repo output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  repo="${tmp}/fixture repo"
  mkdir -p "$repo/.git/objects" "$repo/.git/refs"
  print -r -- 'ref: refs/heads/main' > "$repo/.git/HEAD"

  assert_isolated_git_repo "$repo" "probe fixture" \
    env -i PATH=/usr/bin:/bin GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

  set +e
  output=$(
    (
      assert_isolated_git_repo "$repo" "probe fixture" \
        env -i PATH=/usr/bin:/bin GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
        GIT_INDEX_FILE="${tmp}/escaped.index"
    ) 2>&1
  )
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "fixture git guard accepted escaped GIT_INDEX_FILE"
  [[ "$output" == *"probe fixture git index escaped"* ]] || \
    fail "unexpected escaped-index diagnostic: ${output}"
}

test_default_dispatch_covers_every_defined_test_function() {
  local tmp output exit_status
  local -a reply live_names
  live_names=("${(@ok)functions[(I)test_*]}")
  collect_default_test_cases "${repo_root}/tests/setup_and_health.zsh"
  (( ${reply[(Ie)test_git_packing_health_warns_for_stale_maintenance_locks]} > 0 )) || \
    fail "default dispatch omitted test_git_packing_health_warns_for_stale_maintenance_locks"
  (( ${#reply} == ${#live_names} )) || \
    fail "default dispatch count ${#reply} != live test_* count ${#live_names}"

  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home"
  cat > "${tmp}/synthetic.zsh" <<EOF
#!/usr/bin/env zsh
set -euo pipefail
source "${repo_root}/tests/suite/zsh_runner.zsh"
EOF
  cat >> "${tmp}/synthetic.zsh" <<'EOF'
test_alpha() { print -r -- "ran:alpha" >> "${SYNTH_LOG}"; }
test_beta() { print -r -- "ran:beta" >> "${SYNTH_LOG}"; }
if [[ "${SYNTH_DEFINE_UNLISTED:-0}" == 1 ]]; then
  eval 'test_unlisted() { :; }'
fi
run_suite_cases "${0:A}" "synthetic suite" "$@"
EOF
  chmod +x "${tmp}/synthetic.zsh"
  cp "${tmp}/synthetic.zsh" "${tmp}/duplicate.zsh"
  sed -i '/^run_suite_cases /i test_alpha() { print -r -- "ran:dup" >> "${SYNTH_LOG}"; }' \
    "${tmp}/duplicate.zsh"

  local -a synth_env
  synth_env=(PATH=/usr/bin:/bin HOME="${tmp}/home" USER=dotfiles-test)

  output=$(env -i "${synth_env[@]}" SYNTH_LOG="${tmp}/default.log" \
    zsh "${tmp}/synthetic.zsh" 2>&1) || fail "synthetic default run failed: ${output}"
  [[ "$(<"${tmp}/default.log")" == $'ran:alpha\nran:beta' ]] || \
    fail "synthetic default run violated definition order: $(<"${tmp}/default.log")"
  [[ "$output" == *"synthetic suite passed (2 cases)"* ]] || \
    fail "synthetic default run summary mismatch: ${output}"

  output=$(env -i "${synth_env[@]}" SYNTH_LOG="${tmp}/single.log" \
    zsh "${tmp}/synthetic.zsh" test_beta 2>&1) || fail "synthetic selected run failed: ${output}"
  [[ "$(<"${tmp}/single.log")" == "ran:beta" ]] || \
    fail "synthetic selected run ran wrong cases: $(<"${tmp}/single.log")"
  [[ "$output" == *"synthetic suite passed (1 selected cases)"* ]] || \
    fail "synthetic selected run summary mismatch: ${output}"

  for bad in test_nonexistent fail; do
    set +e
    output=$(env -i "${synth_env[@]}" SYNTH_LOG="${tmp}/bad.log" \
      zsh "${tmp}/synthetic.zsh" "$bad" 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "synthetic runner accepted invalid case ${bad}"
    [[ "$output" == *"unknown test case: ${bad}"* ]] || \
      fail "unexpected diagnostic for ${bad}: ${output}"
  done

  set +e
  output=$(env -i "${synth_env[@]}" SYNTH_LOG="${tmp}/unlisted.log" SYNTH_DEFINE_UNLISTED=1 \
    zsh "${tmp}/synthetic.zsh" 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "synthetic runner silently skipped dynamically defined test_unlisted"
  [[ "$output" == *"defined test_* functions missing from default dispatch"*"test_unlisted"* ]] || \
    fail "unexpected diagnostic for unlisted test: ${output}"

  set +e
  output=$(env -i "${synth_env[@]}" SYNTH_LOG="${tmp}/dup.log" \
    zsh "${tmp}/duplicate.zsh" 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "synthetic runner silently accepted duplicate top-level test_alpha"
  [[ "$output" == *"duplicate test_* function definitions in"*"test_alpha"* ]] || \
    fail "unexpected diagnostic for duplicate test: ${output}"
}

install_test_stubs() {
  local tmp="$1"
  mkdir -p "${tmp}/bin"

  if [[ ! -e "${tmp}/bin/noctalia" ]]; then
    cat > "${tmp}/bin/noctalia" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [[ $# -eq 4 && "$1" == msg && "$2" == plugins && "$3" == enable ]]; then
  if [[ -n "${NOCTALIA_TEST_LOG:-}" ]]; then
    printf '%s\n' "$*" >> "$NOCTALIA_TEST_LOG"
  fi
  exit "${NOCTALIA_ENABLE_STATUS:-0}"
fi
if [[ $# -eq 2 && "$1" == msg && "$2" == theme-mode-get ]]; then
  printf '%s\n' "${NOCTALIA_TEST_THEME_MODE:-dark}"
  exit "${NOCTALIA_TEST_THEME_MODE_STATUS:-0}"
fi
if [[ $# -eq 2 && "$1" == msg && "$2" == templates-apply ]]; then
  if [[ -n "${NOCTALIA_TEST_LOG:-}" ]]; then
    printf '%s\n' "$*" >> "$NOCTALIA_TEST_LOG"
  fi
  exit "${NOCTALIA_TEST_TEMPLATES_APPLY_STATUS:-0}"
fi
if [[ $# -eq 3 && "$1" == msg && "$2" == plugins && "$3" == list ]]; then
  printf '%s\n' "${NOCTALIA_PLUGIN_LIST:-khughitt/wali-panel [local] 1.0.0 enabled requires walictl
khughitt/prism [local] 1.0.0 enabled requires prism, qs
khughitt/resource-pressure-alert [local] 1.0.0 enabled
khughitt/familiar [local] 0.1.0 enabled requires familiar}"
  exit "${NOCTALIA_PLUGIN_LIST_STATUS:-0}"
fi
if [[ $# -ge 2 && "$1" == config && "$2" == validate ]]; then
  exec /usr/bin/noctalia "$@"
fi
if [[ $# -eq 3 && "$1" == config && "$2" == export && "$3" == merged ]]; then
  exec /usr/bin/noctalia "$@"
fi
if [[ $# -eq 2 && "$1" == theme && "$2" == --list-templates ]]; then
  if [[ -n "${NOCTALIA_TEMPLATE_LIST:-}" ]]; then
    printf '%s\n' "$NOCTALIA_TEMPLATE_LIST"
    exit 0
  fi
  exec /usr/bin/noctalia "$@"
fi
printf 'unexpected Noctalia test command:' >&2
printf ' %q' "$@" >&2
printf '\n' >&2
exit 64
EOF
    chmod +x "${tmp}/bin/noctalia"
  fi

  if [[ ! -e "${tmp}/bin/prism" ]]; then
    cat > "${tmp}/bin/prism" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

[[ "$*" == doctor ]] || exit 64
if [[ -n "${PRISM_DOCTOR_LOG:-}" ]]; then
  printf '%s\n' "$*" >> "$PRISM_DOCTOR_LOG"
fi
if [[ "${PRISM_DOCTOR_STATUS:-0}" -ne 0 ]]; then
  printf '%s\n' "doctor: niri: generated file missing: prism.kdl" >&2
  exit "$PRISM_DOCTOR_STATUS"
fi
printf '%s\n' "doctor: ok"
EOF
    chmod +x "${tmp}/bin/prism"
  fi

  if [[ ! -e "${tmp}/bin/host-budget" ]]; then
    cat > "${tmp}/bin/host-budget" <<'EOF'
#!/usr/bin/env python3
"""Stand-in for host-budget: `show` and `check` validate a governor policy."""
import argparse
import os
import pathlib
import sys

parser = argparse.ArgumentParser(prog="host-budget")
sub = parser.add_subparsers(dest="subcmd")
show = sub.add_parser("show")
show.add_argument("--policy", type=pathlib.Path)
show.add_argument("--json", action="store_true")
check = sub.add_parser("check")
check.add_argument("--policy", type=pathlib.Path)

args, extra = parser.parse_known_args()
if args.subcmd is None:
    sys.exit(0)
if extra:
    # As the command does: `show --interval` and every other unknown option is usage.
    print(f"host-budget: unrecognized arguments: {' '.join(extra)}", file=sys.stderr)
    sys.exit(2)

policy_path = args.policy
if policy_path is None:
    config_home = os.environ.get("XDG_CONFIG_HOME")
    if not config_home:
        config_home = os.path.join(os.environ.get("HOME", ""), ".config")
    policy_path = pathlib.Path(config_home) / "hostkit" / "governor.toml"

# hostkit's own loader where the registered checkout has the governor; a check of
# the required tables otherwise.
load_policy = None
cand = os.environ.get("REPO_HOSTKIT_BUDGET", "")
if cand and os.path.isfile(cand):
    try:
        sys.path.insert(0, str(pathlib.Path(cand).resolve().parents[1] / "src"))
        from hostkit.governor.policy import load_policy
    except Exception:
        pass
try:
    if load_policy is not None:
        load_policy(policy_path)
    else:
        import tomllib
        data = tomllib.loads(policy_path.read_text())
        if isinstance(data.get("profiles"), dict):
            raise ValueError("old budget policy")
        for key in ("governor", "enforce"):
            if not isinstance(data.get(key), bool):
                raise ValueError(f"{key} must be a boolean")
        for key in ("slices", "scope", "modes"):
            if not (isinstance(data.get(key), dict) and data[key]):
                raise ValueError(f"{key} must be a table")
except Exception as err:
    print(f"host-budget: {err}", file=sys.stderr)
    sys.exit(1 if args.subcmd == "check" else 2)
if args.subcmd == "show":
    print("state: ungoverned (host test)")
sys.exit(0)
EOF
    chmod +x "${tmp}/bin/host-budget"
  fi

  if [[ -d "${tmp}/home/d/hostkit/bin" ]]; then
    cp "${tmp}/bin/host-budget" "${tmp}/home/d/hostkit/bin/host-budget"
    chmod +x "${tmp}/home/d/hostkit/bin/host-budget"
  fi

  if [[ ! -e "${tmp}/bin/tasks" ]]; then
    cat > "${tmp}/bin/tasks" <<'EOF'
#!/usr/bin/env python3
import json
import os
import pathlib
import sys
import tomllib

args = sys.argv[1:]
prefixes = None
if (
    len(args) == 3
    and args[0] == "resolve"
    and args[2] == "--json"
    and args[1] != "--"
    and not args[1].startswith("-")
):
    prefixes = [args[1]]
elif len(args) >= 4 and args[:3] == ["resolve", "--json", "--"]:
    prefixes = args[3:]

resolving = prefixes is not None
if resolving or args == ["projects", "--paths", "--json"]:
    mode = os.environ.get("TASKS_STUB_MODE", "")
    if resolving and mode == "resolve_notice":
        sys.stderr.write("tasks: simulated notice\n")
    if mode == "nonzero":
        sys.stderr.write("tasks: simulated registry error\n")
        sys.exit(1)
    if mode == "bad_json":
        sys.stdout.write("{invalid json\n")
        sys.exit(0)
    if mode == "bare_list":
        sys.stdout.write("[]\n")
        sys.exit(0)
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ.get("HOME", ""), ".config")
    reg = pathlib.Path(xdg) / "tasks" / "projects.toml"
    projects = []
    routed = {}
    if reg.is_file():
        data = tomllib.loads(reg.read_text())
        table = data.get("projects", data)
        if isinstance(table, dict):
            for prefix, entry in table.items():
                if isinstance(entry, str) and entry:
                    projects.append({"prefix": prefix, "root": entry})
                elif isinstance(entry, dict) and "routed" in entry:
                    routed[prefix] = entry["routed"]
                elif isinstance(entry, dict):
                    root = entry.get("root") or entry.get("path")
                    if isinstance(root, str) and root:
                        projects.append({"prefix": prefix, "root": root})
    if resolving:
        known = os.environ.get("TASKS_STUB_ONLY")
        allowed = set(known.split()) if known is not None else None
        results = []
        for prefix in prefixes:
            if allowed is not None and prefix not in allowed:
                sys.stderr.write(f"tasks: simulated error for {prefix}\n")
                sys.exit(1)
            found = [p for p in projects if p["prefix"] == prefix]
            row = {"input": prefix, "kind": "prefix", "prefix": prefix,
                   "status": "resolved" if found else "unregistered"}
            if found:
                row["root"] = row["checkout"] = found[0]["root"]
            elif prefix in routed:
                row["checkout"] = routed[prefix]
                row["routed"] = {"prefix": prefix, "records_host": "elsewhere"}
            results.append(row)
        print(json.dumps({"results": results, "warnings": []}))
        sys.exit(0)
    print(json.dumps({"projects": projects, "warnings": []}))
    sys.exit(0)
sys.stderr.write(f"tasks stub: unexpected arguments: {args!r}\n")
sys.exit(1)
EOF
    chmod +x "${tmp}/bin/tasks"
  fi
}

# Setup and health run in an environment built key by key, so a failing case
# cannot print a credential the test process inherited. Callers' control
# variables pass through by name.
child_env() {
  local tmp="$1" name
  reply=(
    HOME="${tmp}/home" USER=dotfiles-test LOGNAME=dotfiles-test
    PATH="${TEST_PATH:-${tmp}/home/.local/bin:${tmp}/bin:$PATH}" TMPDIR="${TMPDIR:-/tmp}"
    XDG_CACHE_HOME="${tmp}/cache" XDG_CONFIG_HOME="${XDG_CONFIG_HOME_OVERRIDE:-${tmp}/config}"
    XDG_DATA_HOME="${tmp}/data" XDG_STATE_HOME="${tmp}/home/.local/state"
    WORKTREE_SCAN_ROOT="${WORKTREE_SCAN_ROOT:-${tmp}/home/d}"
    GIT_CONFIG_GLOBAL="${tmp}/home/.gitconfig" GIT_CONFIG_NOSYSTEM=1
    REPO_HOSTKIT_BUDGET="${real_hostkit_src}/bin/host-budget"
    KERNEL_GATE_CONF="${tmp}/kernel-gate.conf" KERNEL_GATE_HELPER="${tmp}/kernel-gate"
  )
  for name in SYSTEMCTL_LOG NOCTALIA_ENABLE_STATUS NOCTALIA_LOG \
      NOCTALIA_PLUGIN_LIST NOCTALIA_PLUGIN_LIST_STATUS NOCTALIA_TEMPLATE_LIST NOCTALIA_TEST_LOG \
      NOCTALIA_TEST_THEME_MODE NOCTALIA_TEST_THEME_MODE_STATUS \
      NOCTALIA_TEST_TEMPLATES_APPLY_STATUS NOCTALIA_WALLPAPER_PATH \
      PRISM_DOCTOR_LOG PRISM_DOCTOR_STATUS PRISM_REQUIREMENTS_STATUS PRISM_TEST_HOSTNAME \
      TASKS_STUB_MODE TASKS_STUB_ONLY MINDFUL_OWNER_LOG MINDFUL_OWNER_STATUS; do
    if (( ${+parameters[$name]} )); then
      reply+=("${name}=${(P)name}")
    fi
  done
}

run_fixture_command() {
  local tmp="$1"
  local -a reply
  shift

  child_env "$tmp"
  env -i "${reply[@]}" "$@"
}

seed_external_checkouts() {
  local tmp="$1"
  local tasks_reg="${XDG_CONFIG_HOME_OVERRIDE:-${tmp}/config}/tasks/projects.toml"

  mkdir -p "${tmp}/bin"
  if [[ "${LOOKOUT_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/lookout/bin"
    printf '#!/bin/sh\nexit 0\n' > "${tmp}/home/d/lookout/bin/lookout"
    chmod +x "${tmp}/home/d/lookout/bin/lookout"
  fi
  mkdir -p "${tmp}/home/d/prism/integrations/niri"
  touch "${tmp}/home/d/prism/integrations/niri/noctalia-palette.template"
  if [[ "${PRISM_PLUGIN_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/prism/integrations/noctalia-plugin" "${tmp}/home/d/prism/bin"
    touch "${tmp}/home/d/prism/integrations/noctalia-plugin/plugin.toml"
    if [[ ! -e "${tmp}/home/d/prism/bin/prism" ]]; then
      printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/home/d/prism/bin/prism"
      chmod +x "${tmp}/home/d/prism/bin/prism"
    fi
  fi
  if [[ "${WALI_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/wali/integrations/noctalia-plugin" \
      "${tmp}/home/d/wali/systemd" "${tmp}/home/d/wali/bin"
    touch "${tmp}/home/d/wali/integrations/noctalia-plugin/plugin.toml"
    touch "${tmp}/home/d/wali/systemd/wali-rotate.service" \
      "${tmp}/home/d/wali/systemd/wali-rotate.timer" \
      "${tmp}/home/d/wali/systemd/wali-phone-sync.service" \
      "${tmp}/home/d/wali/systemd/wali-phone-sync.timer"
    printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/home/d/wali/bin/walictl"
    chmod +x "${tmp}/home/d/wali/bin/walictl"
  fi
  if [[ "${RESOURCE_ALERT_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/noctalia-resource-alert"
    touch "${tmp}/home/d/noctalia-resource-alert/plugin.toml"
  fi
  if [[ "${FAMILIAR_PLUGIN_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/familiar/integrations/noctalia-plugin"
    touch "${tmp}/home/d/familiar/integrations/noctalia-plugin/plugin.toml"
  fi
  if [[ "${OHAI_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/ohai/src"
    touch "${tmp}/home/d/ohai/src/shell.qml"
  fi
  if [[ "${OPS_SOURCE_PRESENT:-true}" == true ]]; then
    # the systemd phase links obs-index.service and obs-index.timer out of the
    # ops checkout, which a test HOME does not have
    mkdir -p "${tmp}/home/d/ops/systemd/user" "${tmp}/home/d/ops/bin"
    touch "${tmp}/home/d/ops/systemd/user/obs-index.service" \
      "${tmp}/home/d/ops/systemd/user/obs-index.timer" \
      "${tmp}/home/d/ops/systemd/user/band-upkeep.service" \
      "${tmp}/home/d/ops/systemd/user/band-upkeep.timer"
    touch "${tmp}/home/d/ops/bin/ops-policy" "${tmp}/home/d/ops/bin/gh"
  fi
  if [[ "${BAND_SOURCE_PRESENT:-true}" == true ]]; then
    # titan's own manifest links the launcher out of the band checkout
    mkdir -p "${tmp}/home/d/band/bin"
    printf '#!/bin/sh\ncommand -v tasks >/dev/null || exit 127\nprintf "band:%%s\\n" "$*"\n' \
      > "${tmp}/home/d/band/bin/band"
    chmod +x "${tmp}/home/d/band/bin/band"
  fi
  if [[ "${HOSTKIT_SOURCE_PRESENT:-true}" == true ]]; then
    mkdir -p "${tmp}/home/d/hostkit/bin" "${tmp}/home/d/hostkit/systemd/user"
    if [[ "${HOSTKIT_RETENTION_UNITS_PRESENT:-true}" == true ]]; then
      touch "${tmp}/home/d/hostkit/systemd/user/git-index-retention.service" \
        "${tmp}/home/d/hostkit/systemd/user/git-index-retention.timer"
    fi
    if [[ "${HOSTKIT_CONVERGENCE_UNITS_PRESENT:-true}" == true ]]; then
      touch "${tmp}/home/d/hostkit/systemd/user/git-index-health.service" \
        "${tmp}/home/d/hostkit/systemd/user/git-index-health.timer"
    fi
    local hostkit_src="${HOSTKIT_SRC:-$real_hostkit_src}"
    if [[ -n "$hostkit_src" && -d "$hostkit_src" ]]; then
      cp "${hostkit_src}/install.toml" "${tmp}/home/d/hostkit/install.toml"
      cp -R "${hostkit_src}/src" "${tmp}/home/d/hostkit/src"
      for b in hostkit-config worktree hostkit-links work-link host-launch host-load host-drift host-governor git-index-retention git-index-health; do
        if [[ -f "${hostkit_src}/bin/${b}" ]]; then
          cp "${hostkit_src}/bin/${b}" "${tmp}/home/d/hostkit/bin/${b}"
          chmod +x "${tmp}/home/d/hostkit/bin/${b}"
        fi
      done
      cp "${hostkit_src}/systemd/user/work-link.service" "${tmp}/home/d/hostkit/systemd/user/work-link.service"
      cp "${hostkit_src}/systemd/user/work-link.timer" "${tmp}/home/d/hostkit/systemd/user/work-link.timer"
    else
      cat > "${tmp}/home/d/hostkit/install.toml" <<'EOF'
[links]
"~/.local/bin/work-link" = "bin/work-link"
"~/.local/bin/worktree" = "bin/worktree"
"~/.local/bin/host-budget" = "bin/host-budget"
"~/.local/bin/host-load" = "bin/host-load"
"~/.local/bin/host-drift" = "bin/host-drift"
"~/.local/bin/hostkit-links" = "bin/hostkit-links"
"$XDG_CONFIG_HOME/systemd/user/work-link.service" = "systemd/user/work-link.service"
"$XDG_CONFIG_HOME/systemd/user/work-link.timer" = "systemd/user/work-link.timer"
EOF
      cat > "${tmp}/home/d/hostkit/bin/hostkit-links" <<'EOF'
#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import subprocess
import sys
import tomllib

parser = argparse.ArgumentParser()
parser.add_argument("--check", action="store_true")
parser.add_argument("--apply", action="store_true")
parser.add_argument("--manifest", type=pathlib.Path, required=True)
parser.add_argument("--root", type=pathlib.Path, required=True)
parser.add_argument("--home", type=pathlib.Path, required=True)
args = parser.parse_args()

home = args.home.resolve()
xdg_config = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config")))
projects = None

def get_projects():
    global projects
    if projects is None:
        res = subprocess.run(["tasks", "projects", "--paths", "--json"], text=True, capture_output=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip())
        projects = {p["prefix"]: pathlib.Path(p["root"]).resolve() for p in json.loads(res.stdout)["projects"]}
    return projects

def show(p):
    if p == home:
        return "~"
    try:
        return f"~/{p.relative_to(home)}"
    except ValueError:
        return str(p)

def expand_dest(dest):
    if dest == "~":
        return home
    if dest.startswith("~/"):
        return home / dest[2:]
    if dest == "$XDG_CONFIG_HOME":
        return xdg_config
    if dest.startswith("$XDG_CONFIG_HOME/"):
        return xdg_config / dest[len("$XDG_CONFIG_HOME/"):]
    return pathlib.Path(dest)

def resolve_target(val, root):
    if ":" in val:
        prefix, rel = val.split(":", 1)
        projs = get_projects()
        if prefix not in projs:
            return pathlib.Path(val), "not registered on this machine"
        c = projs[prefix]
        if not (c.is_dir() and not c.is_symlink()):
            return c / rel, f"checkout not present at {c}"
        return c / rel, None
    return root / val, None

def load_all(manifest_path, root):
    data = tomllib.loads(manifest_path.read_text())
    entries = []
    for inc in data.get("include", []):
        if ":" in inc:
            prefix, rel = inc.split(":", 1)
            projs = get_projects()
            if prefix not in projs:
                entries.append(("include", pathlib.Path(prefix), pathlib.Path(inc), "not registered on this machine"))
                continue
            c = projs[prefix]
            if not (c.is_dir() and not c.is_symlink()):
                entries.append(("include", c, pathlib.Path(inc), f"checkout not present at {c}"))
                continue
            entries.extend(load_all((c / rel).resolve(), c))
        else:
            inc_p = (manifest_path.parent / inc).resolve()
            entries.extend(load_all(inc_p, inc_p.parent))
    for d_str, t_str in data.get("directories", {}).items():
        t, sr = resolve_target(t_str, root)
        entries.append(("directory", expand_dest(d_str), t, sr))
    for d_str, t_str in data.get("links", {}).items():
        t, sr = resolve_target(t_str, root)
        entries.append(("link", expand_dest(d_str), t, sr))
    for d_str, t_str in data.get("retired", {}).items():
        t_list = [t_str] if isinstance(t_str, str) else t_str
        entries.append(("retired", expand_dest(d_str), tuple(resolve_target(x, root)[0] for x in t_list), None))
    return entries

try:
    entries = load_all(args.manifest.resolve(), args.root.resolve())
    for kind, link, target, sr in entries:
        if kind not in ("retired", "include") and sr is None and not target.exists():
            print(f"hostkit-links: {args.manifest.name}: {link}: target {target} does not exist", file=sys.stderr)
            sys.exit(2)
except Exception as exc:
    print(f"hostkit-links: {args.manifest.name}: {exc}", file=sys.stderr)
    sys.exit(2)

def owns(link, target):
    try:
        raw = os.readlink(link)
    except OSError:
        return False
    actual = (link.parent / raw).parent.resolve() / (link.parent / raw).name
    targets = target if isinstance(target, tuple) else (target,)
    return any(actual == t.parent.resolve() / t.name for t in targets)

rows = []
converting = set()
for kind, link, target, sr in sorted(entries, key=lambda e: (e[0] != "directory", len(e[1].parts))):
    if sr is not None:
        rows.append(("skipped", link, sr, kind, target))
        continue
    if any(p in converting for p in link.parents):
        name, detail = ("ok" if kind == "retired" else "create"), ""
    elif kind == "retired":
        if link.is_symlink():
            name, detail = ("remove", "") if owns(link, target) else ("refuse", f"a foreign link is there: {os.readlink(link)}")
        elif not link.exists():
            name, detail = "ok", ""
        else:
            name, detail = "refuse", "a real file or directory is there"
    elif kind == "directory":
        if link.is_symlink():
            name, detail = ("convert", f"was {os.readlink(link)}") if owns(link, target) else ("refuse", f"a foreign link is there: {os.readlink(link)}")
        elif link.is_dir() and not link.is_symlink():
            name, detail = "ok", ""
        elif link.exists():
            name, detail = "refuse", "a real file is there"
        else:
            name, detail = "create", ""
    else:
        if link.is_symlink():
            if link.exists() and owns(link, target):
                name, detail = "ok", ""
            elif link.exists() and not link.resolve().is_relative_to(args.root.resolve()):
                name, detail = "refuse", f"a foreign link is there: {os.readlink(link)}"
            else:
                name, detail = "repoint", f"was {os.readlink(link)}"
        elif link.exists():
            name, detail = "refuse", f"a real {'directory' if link.is_dir() else 'file'} is there"
        else:
            name, detail = "create", ""
    if name == "convert":
        converting.add(link)
    rows.append((name, link, detail, kind, target))

for name, link, detail, _, _ in rows:
    print(f"{name}\t{show(link)}\t{detail}".rstrip("\t"))

if args.check:
    sys.exit(1 if any(r[0] in ("create", "repoint", "convert", "remove", "refuse") for r in rows) else 0)
if args.apply:
    if any(r[0] == "refuse" for r in rows):
        sys.exit(1)
    for name, link, _, kind, target in rows:
        if kind == "directory":
            if name == "convert":
                link.unlink()
            link.mkdir(parents=True, exist_ok=True)
        elif kind == "retired" and name == "remove":
            link.unlink()
        elif kind == "link" and name in ("create", "repoint"):
            link.parent.mkdir(parents=True, exist_ok=True)
            if link.is_symlink():
                link.unlink()
            link.symlink_to(target)
sys.exit(0)
EOF
      chmod +x "${tmp}/home/d/hostkit/bin/hostkit-links"
      cat > "${tmp}/home/d/hostkit/bin/hostkit-config" <<'EOF'
#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import tomllib

parser = argparse.ArgumentParser()
parser.add_argument("--json", action="store_true")
args = parser.parse_args()

home = pathlib.Path(os.environ.get("HOME", "/tmp"))
config_home = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config")))
config_file = config_home / "hostkit" / "config.toml"

scan_root = None
if config_file.is_file():
    data = tomllib.loads(config_file.read_text())
    storage = data.get("storage", {})
    sync_root = storage.get("sync_root")
    if sync_root:
        if sync_root.startswith("~/"):
            scan_root = str(home / sync_root[2:])
        else:
            scan_root = sync_root

env_scan_root = os.environ.get("WORKTREE_SCAN_ROOT")
if env_scan_root:
    scan_root = env_scan_root

if args.json:
    print(json.dumps({"scan_root": scan_root}))
else:
    print(scan_root or "")
EOF
      chmod +x "${tmp}/home/d/hostkit/bin/hostkit-config"
      touch "${tmp}/home/d/hostkit/bin/work-link" \
            "${tmp}/home/d/hostkit/bin/worktree" \
            "${tmp}/home/d/hostkit/bin/host-budget" \
            "${tmp}/home/d/hostkit/bin/host-load" \
            "${tmp}/home/d/hostkit/bin/host-drift" \
            "${tmp}/home/d/hostkit/systemd/user/work-link.service" \
            "${tmp}/home/d/hostkit/systemd/user/work-link.timer"
      chmod +x "${tmp}/home/d/hostkit/bin/work-link" \
               "${tmp}/home/d/hostkit/bin/worktree" \
               "${tmp}/home/d/hostkit/bin/host-budget" \
               "${tmp}/home/d/hostkit/bin/host-load" \
               "${tmp}/home/d/hostkit/bin/host-drift"
    fi
    local -a git_env
    git_env=(HOME="${tmp}/home" XDG_CONFIG_HOME="${tmp}/config"
      PATH=/usr/bin:/bin GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1)
    mkdir -p "${tmp}/home/d/hostkit/.git/objects" "${tmp}/home/d/hostkit/.git/refs"
    printf 'ref: refs/heads/main\n' > "${tmp}/home/d/hostkit/.git/HEAD"
    assert_isolated_git_repo "${tmp}/home/d/hostkit" "hostkit fixture" env -i "${git_env[@]}"
    env -i "${git_env[@]}" git -C "${tmp}/home/d/hostkit" -c init.defaultBranch=main init -q
  fi
  install_test_stubs "$tmp"
  if [[ ! -f "$tasks_reg" ]]; then
    mkdir -p "${tasks_reg:h}"
    cat > "$tasks_reg" <<EOF
[projects]
hostkit = "${tmp}/home/d/hostkit"
wali = "${tmp}/home/d/wali"
prism = "${tmp}/home/d/prism"
pressure = "${tmp}/home/d/noctalia-resource-alert"
fam = "${tmp}/home/d/familiar"
ohai = "${tmp}/home/d/ohai"
ops = "${tmp}/home/d/ops"
look = "${tmp}/home/d/lookout"
EOF
    if [[ "${BAND_SOURCE_PRESENT:-true}" == true ]]; then
      print -r -- "band = \"${tmp}/home/d/band\"" >> "$tasks_reg"
    fi
  fi
}

prepare_manifest_fixture() {
  local tmp="$1" fixture="$2"
  seed_external_checkouts "$tmp"
  cp "${repo_root}/install.toml" "$fixture/install.toml"
  cp "${repo_root}/install-linux.toml" "$fixture/install-linux.toml"
  cp "${repo_root}/install-graphical.toml" "$fixture/install-graphical.toml"
  python3 - "$fixture" <<'PY'
import pathlib, sys, tomllib
root = pathlib.Path(sys.argv[1])
for name in ("install.toml", "install-linux.toml", "install-graphical.toml"):
    data = tomllib.loads((root / name).read_text())
    for rel in data.get("directories", {}).values():
        if ":" not in rel:
            (root / rel).mkdir(parents=True, exist_ok=True)
    for rel in data.get("links", {}).values():
        if ":" not in rel:
            target = root / rel
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("")
PY
}

run_setup() {
  local tmp="$1"
  local setup_root="${SETUP_ROOT:-$repo_root}"
  shift

  seed_external_checkouts "$tmp"
  cat > "${tmp}/bin/hostname" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${PRISM_TEST_HOSTNAME:-dotfiles-test-unconfigured}"
EOF
  chmod +x "${tmp}/bin/hostname"
  for command in xan crush codex; do
    [[ -x "${tmp}/bin/${command}" ]] && continue
    cat > "${tmp}/bin/${command}" <<'EOF'
#!/usr/bin/env bash
printf '#compdef %s\n' "$(basename "$0")"
EOF
    chmod +x "${tmp}/bin/${command}"
  done

  run_fixture_command "$tmp" \
    DOTFILES_OPENCODE_RUNTIME_SOURCE="${tmp}/opencode-runtime-source" \
    bash "${setup_root}/setup.sh" "$@"
}

run_health() {
  local tmp="$1"
  shift

  install_test_stubs "$tmp"

  run_fixture_command "$tmp" "${repo_root}/bin/dotfiles-health" "$@"
}

# The links setup's hostkit-policy phase makes on titan, for a health run as titan.
link_titan_hostkit_policies() {
  local tmp="$1" policy
  mkdir -p "${tmp}/config/hostkit"
  for policy in governor.toml budget.toml; do
    ln -s "${repo_root}/hosts/titan/${policy}" "${tmp}/config/hostkit/${policy}"
  done
}

# The links of titan's own manifest, for a health run as titan.
link_titan_manifest() {
  local tmp="$1" unit
  mkdir -p "${tmp}/config/systemd/user" "${tmp}/home/.local/bin"
  for unit in band-upkeep.service band-upkeep.timer; do
    ln -s "${tmp}/home/d/ops/systemd/user/${unit}" "${tmp}/config/systemd/user/${unit}"
  done
  ln -s "${tmp}/home/d/band/bin/band" "${tmp}/home/.local/bin/band"
  for unit in tool-cache-clean.{service,timer,tmpfiles.conf}; do
    ln -s "${repo_root}/hosts/titan/systemd/user/${unit}" "${tmp}/config/systemd/user/${unit}"
  done
}

prepare_health_fixture() {
  local tmp="$1" output

  output=$(run_setup "$tmp" --link-only --headless 2>&1) || fail "health fixture setup failed: $output"
  output=$(run_setup "$tmp" --link-only --only app-config 2>&1) || fail "health fixture app-config failed: $output"
  output=$(run_setup "$tmp" --link-only --only noctalia-plugins 2>&1) || fail "health fixture plugins failed: $output"
}

test_setup_and_health_install_safe_noctalia_stubs() {
  local setup_tmp health_tmp log exit_status
  setup_tmp=$(make_tmpdir)
  health_tmp=$(make_tmpdir)
  register_tmp_cleanup "$setup_tmp"
  register_tmp_cleanup "$health_tmp"
  log="${setup_tmp}/noctalia.log"

  NOCTALIA_TEST_LOG="$log" run_setup "$setup_tmp" --help >/dev/null
  NOCTALIA_TEST_LOG="$log" PATH="${setup_tmp}/bin:$PATH" \
    noctalia msg plugins enable test/never-live
  [[ "$(<"$log")" == "msg plugins enable test/never-live" ]] || \
    fail "Noctalia enable stub did not capture the exact IPC call"

  if PATH="${setup_tmp}/bin:$PATH" noctalia msg plugins disable test/never-live; then
    exit_status=0
  else
    exit_status=$?
  fi
  (( exit_status == 64 )) || fail "Noctalia test stub forwarded an unknown mutating command"

  run_health "$health_tmp" --help >/dev/null
  [[ -x "${health_tmp}/bin/noctalia" ]] || \
    fail "run_health did not install its own Noctalia stub"
}

test_active_noctalia_code_has_no_v4_ipc() {
  local output exit_status files=(
    "${repo_root}/niri/config.kdl"
    "${repo_root}/setup.sh"
    "${repo_root}/bin/dotfiles-health"
  )

  set +e
  output=$(rg -n 'noctalia-shell|qs.*ipc.*(wallpaper|launcher|controlCenter|settings|volume|brightness)' \
    "${files[@]}" 2>&1)
  exit_status=$?
  set -e

  case "$exit_status" in
    0) fail "active code still contains Noctalia v4 IPC: ${output}" ;;
    1) ;;
    *) fail "active Noctalia v4 scan failed: ${output}" ;;
  esac
}

test_dotfiles_health_flags_a_copied_install() {
  local tmp output exit_status copy_path
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/copy/bin" "${tmp}/home/bin"
  cp "${repo_root}/bin/dotfiles-health" "${tmp}/copy/bin/"
  cp "${repo_root}/bin/dotfiles-health" "${tmp}/home/bin/dotfiles-health"

  for copy_path in "${tmp}/copy/bin/dotfiles-health" "${tmp}/home/bin/dotfiles-health"; do
    set +e
    output=$(run_fixture_command "$tmp" "$copy_path" 2>&1)
    exit_status=$?
    set -e

    [[ "$exit_status" -ne 0 ]] || fail "health accepted a copied install: ${copy_path}"
    [[ "$output" == *"copied install"* ]] || \
      fail "health did not explain the copied install (${copy_path}): ${output}"
    [[ "$output" != *"dotfiles-setup-data.bash: No such file"* ]] || \
      fail "health still died on the missing setup data instead of its own check: ${output}"
  done
}

test_active_noctalia_code_has_no_v4_ipc_fails_on_scan_error() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "$tmp/repo/niri"
  cp "${repo_root}/niri/config.kdl" "$tmp/repo/niri/config.kdl"
  cp "${repo_root}/setup.sh" "$tmp/repo/setup.sh"

  set +e
  output=$(repo_root="$tmp/repo" test_active_noctalia_code_has_no_v4_ipc 2>&1)
  exit_status=$?
  set -e

  [[ "$exit_status" -ne 0 ]] || fail "active Noctalia v4 scan should fail on a missing input"
  [[ "$output" == *"active Noctalia v4 scan failed"* ]] || \
    fail "active Noctalia v4 scan should report its scan error: ${output}"
}

test_setup_dry_run_link_only_does_not_write_home() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(run_setup "$tmp" --dry-run --link-only --headless)

  [[ "$output" == *"[DRY-RUN]"* ]] || fail "expected dry-run output"
  [[ "$output" == *"==> Shell links"* ]] || fail "expected shell links phase"
  [[ "$output" == *"==> Systemd user units"* ]] || fail "expected systemd user units phase"
  [[ "$output" == *"==> Package installation"* ]] || fail "expected package installation phase"
  [[ ! -e "${tmp}/home/.bashrc" ]] || fail "dry-run should not create ~/.bashrc"
  [[ ! -e "${tmp}/home/.bash_profile" ]] || fail "dry-run should not create ~/.bash_profile"
  [[ ! -e "${tmp}/home/.zshrc" ]] || fail "dry-run should not create ~/.zshrc"
  [[ ! -e "${tmp}/home/.shell" ]] || fail "dry-run should not create ~/.shell"
  [[ ! -e "${tmp}/config/systemd/user/dropbox-ignore-flux.timer" ]] || \
    fail "dry-run should not link systemd user timer"
  [[ ! -e "${tmp}/config/systemd/user/work-link.timer" ]] || fail "dry-run should not link work-link timer"
  [[ ! -e "${tmp}/data/zinit" ]] || fail "link-only dry-run should not clone zinit"

  rm -rf "$tmp"
}

test_setup_link_only_creates_expected_links_without_external_clones() {
  local tmp unit command event
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  run_setup "$tmp" --link-only --headless >/dev/null

  local opencode_local="${tmp}/config/opencode.local"
  [[ "${tmp}/config/opencode" -ef "$opencode_local" ]] || \
    fail "expected OpenCode config to use machine-local backing"
  [[ "${opencode_local}/opencode.json" -ef \
      "${repo_root}/opencode/opencode.json" ]] || \
    fail "expected tracked OpenCode server config link"
  [[ "${opencode_local}/cli.json" -ef \
      "${repo_root}/opencode/cli.json" ]] || \
    fail "expected tracked OpenCode CLI config link"
  [[ -L "${opencode_local}/themes/noctalia.json" ]] || \
    fail "expected dangling-safe OpenCode theme link"

  [[ -L "${tmp}/home/.bashrc" ]] || fail "expected ~/.bashrc symlink"
  [[ "$(readlink "${tmp}/home/.bashrc")" == "${repo_root}/bashrc" ]] || \
    fail "expected ~/.bashrc to point at repo bashrc"
  [[ -L "${tmp}/home/.bash_profile" ]] || fail "expected ~/.bash_profile symlink"
  [[ "$(readlink "${tmp}/home/.bash_profile")" == "${repo_root}/bash_profile" ]] || \
    fail "expected ~/.bash_profile to point at repo bash_profile"
  [[ -L "${tmp}/home/.zshrc" ]] || fail "expected ~/.zshrc symlink"
  [[ "$(readlink "${tmp}/home/.zshrc")" == "${repo_root}/zshrc" ]] || \
    fail "expected ~/.zshrc to point at repo zshrc"
  [[ -L "${tmp}/home/.shell" ]] || fail "expected ~/.shell symlink"
  for command in ops-policy gh; do
    [[ "${tmp}/home/.local/bin/${command}" -ef "${tmp}/home/d/ops/bin/${command}" ]] || \
      fail "expected ${command} on PATH from the ops checkout"
  done
  for event in pre-commit commit-msg pre-push; do
    [[ "$(run_fixture_command "$tmp" git config --global --get "hook.ops-policy-${event}.event")" == "$event" ]] || \
      fail "expected a global ops-policy hook for ${event}"
  done
  [[ -d "${tmp}/config/lsd" && ! -L "${tmp}/config/lsd" ]] || \
    fail "expected a writable LSD config directory"
  [[ "${tmp}/config/lsd/config.yaml" -ef "${repo_root}/lsd/config.yaml" ]] || \
    fail "expected tracked LSD config link"
  [[ -d "${tmp}/config/yazi" && ! -L "${tmp}/config/yazi" ]] || \
    fail "expected a writable Yazi config directory"
  [[ "${tmp}/config/yazi/yazi.toml" -ef "${repo_root}/yazi/yazi.toml" ]] || \
    fail "expected tracked Yazi config link"
  [[ -L "${tmp}/config/systemd/user/dropbox-ignore-flux.timer" ]] || \
    fail "expected linked Dropbox ignore timer"
  [[ -L "${tmp}/config/systemd/user/work-link.timer" ]] || fail "expected linked work-link timer"
  [[ "$(readlink "${tmp}/config/systemd/user/work-link.timer")" == \
      "${tmp}/home/d/hostkit/systemd/user/work-link.timer" ]] || \
    fail "expected work-link timer to point into hostkit checkout"
  [[ -L "${tmp}/config/systemd/user/work-link.service" ]] || fail "expected linked work-link service"
  [[ "$(readlink "${tmp}/config/systemd/user/work-link.service")" == \
      "${tmp}/home/d/hostkit/systemd/user/work-link.service" ]] || \
    fail "expected work-link service to point into hostkit checkout"
  [[ -L "${tmp}/config/hostkit/git-index-retention.json" ]] || fail "expected linked git index retention roster"
  [[ "$(readlink "${tmp}/config/hostkit/git-index-retention.json")" == \
      "${repo_root}/config/hostkit/git-index-retention.json" ]] || \
    fail "expected retention roster to point into repository"
  [[ -L "${tmp}/config/hostkit/config.toml" ]] || fail "expected linked hostkit config"
  [[ "$(readlink "${tmp}/config/hostkit/config.toml")" == \
      "${repo_root}/hostkit/config.toml" ]] || \
    fail "expected hostkit config to point into repository"
  [[ -L "${tmp}/config/systemd/user/niri.service.d/stop-timeout.conf" ]] || \
    fail "expected linked niri stop-timeout override"
  [[ "$(readlink "${tmp}/config/systemd/user/niri.service.d/stop-timeout.conf")" == \
      "${repo_root}/systemd/user/niri.service.d/stop-timeout.conf" ]] || \
    fail "expected niri stop-timeout override to point into the repository"
  for unit in familiar-reap.service familiar-reap.timer familiar-attention.service nm-wired-autoconnect.service; do
    [[ -L "${tmp}/config/systemd/user/${unit}" ]] || \
      fail "expected linked ${unit}"
    [[ "$(readlink "${tmp}/config/systemd/user/${unit}")" == \
        "${repo_root}/systemd/user/${unit}" ]] || \
      fail "expected ${unit} to point into the repository"
  done
  [[ ! -e "${tmp}/config/systemd/user/mindful-docker.service" ]] || \
    fail "setup must not revive the v3 unit"
  for unit in wali-rotate.service wali-rotate.timer wali-phone-sync.service wali-phone-sync.timer; do
    [[ -L "${tmp}/config/systemd/user/${unit}" ]] || \
      fail "expected linked ${unit}"
    [[ "$(readlink "${tmp}/config/systemd/user/${unit}")" == \
        "${tmp}/home/d/wali/systemd/${unit}" ]] || \
      fail "expected ${unit} to point into the wali checkout"
  done
  [[ ! -e "${tmp}/data/zinit" ]] || fail "link-only should not clone zinit"
  [[ ! -e "${tmp}/home/.tmux/plugins/tpm" ]] || fail "link-only should not clone tpm"

  rm -rf "$tmp"
}

test_setup_shell_generates_static_zsh_completions() {
  local tmp command completion_dir
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  run_setup "$tmp" --link-only --headless --only shell >/dev/null

  completion_dir="${tmp}/data/zsh/site-functions"
  for command in xan crush codex; do
    [[ "$(<"${completion_dir}/_${command}")" == "#compdef ${command}" ]] || \
      fail "shell setup should generate static ${command} completion"
  done

  rm -rf "$tmp"
}

test_setup_dry_run_can_enable_user_timers() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(run_setup "$tmp" --dry-run --link-only --headless --enable-user-timers)

  [[ "$output" != *"enable --now mindful-"* ]] || \
    fail "setup must leave mindful activation to cutover"
  [[ "$output" == *"systemctl --user daemon-reload"* ]] || \
    fail "expected dry-run daemon-reload command"
  [[ "$output" == *"systemctl --user enable --now dropbox-ignore-flux.timer"* ]] || \
    fail "expected dry-run timer enable command"
  [[ "$output" == *"systemctl --user enable --now work-link.timer"* ]] || \
    fail "expected dry-run work-link timer enable command"
  [[ "$output" == *"systemctl --user enable --now wali-rotate.timer"* ]] || \
    fail "expected dry-run wali timer enable command"

  rm -rf "$tmp"
}

test_setup_only_runs_selected_phase() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(run_setup "$tmp" --dry-run --link-only --headless --only shell)

  [[ "$output" == *"Only phases: shell"* ]] || fail "expected selected phase summary"
  [[ "$output" == *"==> Shell links"* ]] || fail "expected selected shell phase"
  [[ "$output" != *"==> Common config links"* ]] || fail "should skip unselected common config phase"
  [[ "$output" != *"==> Systemd user units"* ]] || fail "should skip unselected systemd phase"
  [[ "$output" != *"==> Package installation"* ]] || fail "should skip unselected package phase"

  rm -rf "$tmp"
}

test_setup_only_accepts_multiple_phases() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(run_setup "$tmp" --dry-run --link-only --headless --only shell,systemd)

  [[ "$output" == *"Only phases: shell systemd"* ]] || fail "expected multiple selected phases"
  [[ "$output" == *"==> Shell links"* ]] || fail "expected shell phase"
  [[ "$output" == *"==> Systemd user units"* ]] || fail "expected systemd phase"
  [[ "$output" != *"==> Common config links"* ]] || fail "should skip common config phase"

  rm -rf "$tmp"
}

test_setup_only_rejects_unknown_phase() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  set +e
  output=$(run_setup "$tmp" --dry-run --link-only --headless --only missing 2>&1)
  exit_status=$?
  set -e

  [[ "$exit_status" -ne 0 ]] || fail "setup should reject unknown phases"
  [[ "$output" == *"Unknown setup phase: missing"* ]] || fail "expected unknown phase message"

  rm -rf "$tmp"
}

test_setup_names_missing_hostkit_checkout() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  set +e
  output=$(HOSTKIT_SOURCE_PRESENT=false run_setup "$tmp" --link-only --headless --only shell 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "setup accepted a missing hostkit checkout"
  [[ "$output" == *"hostkit checkout missing: ${tmp}/home/d/hostkit/bin/hostkit-links"* ]] || \
    fail "setup did not name the missing hostkit checkout: ${output}"
  [[ "$output" == *"WORKTREE_SCAN_ROOT"* ]] || \
    fail "setup did not name the checkout root setting: ${output}"
  [[ "$output" != *"can't open file"* ]] || \
    fail "setup still ran hostkit-links without a checkout: ${output}"

  rm -rf "$tmp"
}

test_setup_headless_installs_no_font_packages() {
  local tmp output distro_flag
  for distro_flag in --ubuntu ""; do
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

    output=$(print y | run_setup "$tmp" --dry-run --headless ${distro_flag:+$distro_flag} --only packages 2>&1)

    [[ "$output" == *"[DRY-RUN] "*"bat "* ]] || \
      fail "headless ${distro_flag:-arch} setup did not plan its packages: ${output}"
    [[ "$output" != *"fonts-"* && "$output" != *"ttf-"* ]] || \
      fail "headless ${distro_flag:-arch} setup planned font packages: ${output}"
    rm -rf "$tmp"
  done
}

test_setup_ubuntu_omits_missing_and_stale_packages() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(print y | run_setup "$tmp" --dry-run --headless --ubuntu --only packages 2>&1)

  [[ "$output" == *"[DRY-RUN] sudo apt install -y bat "* ]] || \
    fail "Ubuntu setup did not plan its packages: ${output}"
  [[ "$output" != *" fzf"* && "$output" != *"zoxide"* && "$output" != *" lsd"* ]] || \
    fail "Ubuntu setup planned a package 22.04 lacks or ships too old: ${output}"

  rm -rf "$tmp"
}

# The host's own tools without its fd, which can share /usr/bin with the rest.
link_host_tools_without_fd() {
  mkdir -p "$1"
  ln -s /usr/bin/*(N) "$1/"
  rm -f "$1/fd" "$1/fdfind"
}

test_setup_ubuntu_links_fd_to_fdfind() {
  local tmp output test_path
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/bin"
  printf '#!/bin/sh\nexit 0\n' > "${tmp}/bin/fdfind"
  chmod +x "${tmp}/bin/fdfind"
  link_host_tools_without_fd "${tmp}/system"
  test_path="${tmp}/home/.local/bin:${tmp}/bin:${tmp}/system"

  output=$(TEST_PATH="$test_path" run_setup "$tmp" --link-only --headless --only shell 2>&1) || \
    fail "non-Ubuntu shell setup failed: ${output}"
  [[ ! -e "${tmp}/home/.local/bin/fd" ]] || \
    fail "non-Ubuntu shell setup linked fd to fdfind"

  output=$(TEST_PATH="$test_path" run_setup "$tmp" --link-only --headless --ubuntu --only shell 2>&1) || \
    fail "Ubuntu shell setup failed: ${output}"
  [[ "$(readlink "${tmp}/home/.local/bin/fd")" == "${tmp}/bin/fdfind" ]] || \
    fail "Ubuntu shell setup did not link fd to fdfind: ${output}"

  rm -f "${tmp}/home/.local/bin/fd"
  cp "${tmp}/bin/fdfind" "${tmp}/bin/fd"
  output=$(TEST_PATH="$test_path" run_setup "$tmp" --link-only --headless --ubuntu --only shell 2>&1) || \
    fail "Ubuntu shell setup with fd on PATH failed: ${output}"
  [[ ! -e "${tmp}/home/.local/bin/fd" ]] || \
    fail "Ubuntu shell setup shadowed an fd already on PATH"

  # An upstream fd is kept even while ~/.local/bin is not on PATH.
  mv "${tmp}/bin/fd" "${tmp}/home/.local/bin/fd"
  output=$(TEST_PATH="${tmp}/bin:${tmp}/system" \
    run_setup "$tmp" --link-only --headless --ubuntu --only shell 2>&1) || \
    fail "Ubuntu shell setup with an installed fd failed: ${output}"
  [[ -f "${tmp}/home/.local/bin/fd" && ! -L "${tmp}/home/.local/bin/fd" ]] || \
    fail "Ubuntu shell setup replaced an fd in ~/.local/bin: ${output}"

  rm -rf "$tmp"
}

test_setup_ubuntu_links_fd_after_installing_packages() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/bin"
  link_host_tools_without_fd "${tmp}/system"
  # apt, reached through sudo, is what puts fdfind on a first run's PATH.
  cat > "${tmp}/bin/sudo" <<'EOF'
#!/bin/sh
[ "$1 $2" = "apt install" ] || exit 0
printf '#!/bin/sh\nexit 0\n' > "${0%/*}/fdfind"
chmod +x "${0%/*}/fdfind"
EOF
  chmod +x "${tmp}/bin/sudo"

  output=$(print y | TEST_PATH="${tmp}/home/.local/bin:${tmp}/bin:${tmp}/system" \
    run_setup "$tmp" --headless --ubuntu --only shell,packages 2>&1) || \
    fail "Ubuntu first run failed: ${output}"
  [[ "$(readlink "${tmp}/home/.local/bin/fd")" == "${tmp}/bin/fdfind" ]] || \
    fail "Ubuntu first run left fd unlinked after installing fd-find: ${output}"

  rm -rf "$tmp"
}

test_setup_graphical_arch_keeps_font_packages() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(print y | run_setup "$tmp" --dry-run --only packages 2>&1)

  [[ "$output" == *"[DRY-RUN] yay -S ttf-nerd-fonts-symbols"* ]] || \
    fail "graphical Arch setup dropped its font packages: ${output}"

  rm -rf "$tmp"
}

test_noctalia_plugin_phase_links_and_enables_exact_ids() {
  local tmp log
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  log="${tmp}/noctalia.log"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  NOCTALIA_TEST_LOG="$log" run_setup "$tmp" --link-only \
    --only noctalia-plugins >/dev/null

  [[ -L "${tmp}/data/noctalia/plugins/wali-panel" ]]
  [[ -L "${tmp}/data/noctalia/plugins/prism" ]]
  [[ -L "${tmp}/data/noctalia/plugins/resource-pressure-alert" ]] || fail "resource alert source link is missing"
  [[ "$(readlink -f "${tmp}/data/noctalia/plugins/resource-pressure-alert")" == "${tmp}/home/d/noctalia-resource-alert" ]] || fail "resource alert link must resolve to ~/d/noctalia-resource-alert"
  [[ -f "${tmp}/data/noctalia/plugins/wali-panel/plugin.toml" ]]
  [[ -f "${tmp}/data/noctalia/plugins/prism/plugin.toml" ]]
  [[ -f "${tmp}/data/noctalia/plugins/resource-pressure-alert/plugin.toml" ]]
  [[ "$(readlink "${tmp}/data/noctalia/plugins/familiar")" == "${tmp}/home/d/familiar/integrations/noctalia-plugin" ]] || \
    fail "familiar plugin link must point at the familiar checkout's Noctalia plugin"
  [[ ! -e "${tmp}/data/noctalia/plugins/wali-panel/manifest.json" ]]
  [[ ! -e "${tmp}/data/noctalia/plugins/prism/manifest.json" ]]
  [[ ! -e "${tmp}/data/noctalia/plugins/resource-pressure-alert/manifest.json" ]]
  [[ "$(<"$log")" == $'msg plugins enable khughitt/wali-panel\nmsg plugins enable khughitt/prism\nmsg plugins enable khughitt/resource-pressure-alert\nmsg plugins enable khughitt/familiar' ]] || \
    fail "plugin phase did not issue the four exact enable calls: $(<"$log")"
}

test_default_setup_does_not_require_live_noctalia() {
  local tmp fixture output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home/d/prism/bin" "${tmp}/config" "${tmp}/data"
  fixture="${tmp}/repo"
  cp -a "$repo_root" "$fixture"
  cat > "${tmp}/home/d/prism/bin/prism" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

[[ "$*" == "apply niri" || "$*" == "apply kitty" || "$*" == "apply debug-backdrop" ]] || exit 64
exit 0
EOF
  chmod +x "${tmp}/home/d/prism/bin/prism"
  mkdir -p "${tmp}/bin"
  cat > "${tmp}/bin/niri" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

[[ "$1" == validate ]] || exit 64
EOF
  chmod +x "${tmp}/bin/niri"
  set +e
  output=$(NIRI_SOCKET= PRISM_TEST_HOSTNAME=titan NOCTALIA_TEST_THEME_MODE_STATUS=1 SETUP_ROOT="$fixture" \
    run_setup "$tmp" --link-only 2>&1)
  exit_status=$?
  set -e
  (( exit_status == 0 )) || fail "default setup required live Noctalia: ${output}"
  [[ -L "${tmp}/data/noctalia/plugins/wali-panel" ]] || \
    fail "default setup did not link the Noctalia plugins with Noctalia down"
  [[ "$output" == *"linked but not enabled"* ]] || \
    fail "default setup did not say the plugins are linked but not enabled: ${output}"
  [[ -L "${tmp}/data/noctalia/plugins/resource-pressure-alert" && "$output" == *"noctalia msg plugins enable khughitt/resource-pressure-alert"* ]] || \
    fail "offline setup must link resource alerts and name pending activation"
  [[ -L "${tmp}/data/noctalia/plugins/familiar" && "$output" == *"noctalia msg plugins enable khughitt/familiar"* ]] || \
    fail "offline setup must link the familiar plugin and name pending activation: ${output}"
}

test_noctalia_plugin_phase_fails_when_ipc_is_unavailable() {
  local tmp exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  set +e
  NOCTALIA_ENABLE_STATUS=69 run_setup "$tmp" --link-only \
    --only noctalia-plugins >/dev/null 2>&1
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "plugin setup accepted unavailable Noctalia IPC"
}

test_noctalia_plugin_phase_requires_prism_source() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  set +e
  output=$(PRISM_PLUGIN_SOURCE_PRESENT=false run_setup "$tmp" --link-only \
    --only noctalia-plugins 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "plugin setup accepted a missing Prism plugin source"
  [[ "$output" == *"Link source does not exist"* ]] || \
    fail "plugin setup did not explain the missing Prism plugin source"
}

test_noctalia_plugin_phase_requires_wali_source() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  set +e
  output=$(WALI_SOURCE_PRESENT=false run_setup "$tmp" --link-only \
    --only noctalia-plugins 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "plugin setup accepted a missing wali plugin source"
  [[ "$output" == *"Link source does not exist"* && "$output" == *"d/wali/integrations"* ]] || \
    fail "plugin setup did not explain the missing wali plugin source: ${output}"
}

test_noctalia_plugin_phase_requires_resource_source() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  set +e
  output=$(RESOURCE_ALERT_SOURCE_PRESENT=false run_setup "$tmp" --link-only \
    --only noctalia-plugins 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "plugin setup accepted missing resource alert source"
  [[ "$output" == *"Link source does not exist"* && "$output" == *"d/noctalia-resource-alert"* ]] || \
    fail "plugin setup did not name the missing resource source: ${output}"
}

test_noctalia_plugin_phase_requires_familiar_source() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  set +e
  output=$(FAMILIAR_PLUGIN_SOURCE_PRESENT=false run_setup "$tmp" --link-only \
    --only noctalia-plugins 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "plugin setup accepted a missing familiar plugin source"
  [[ "$output" == *"Link source does not exist"* && "$output" == *"d/familiar/integrations/noctalia-plugin"* ]] || \
    fail "plugin setup did not name the missing familiar plugin source: ${output}"
}

test_familiar_plugin_health_failures() {
  local tmp output exit_status defect plugin
  for defect in wrong-link missing-manifest disabled; do
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
    prepare_health_fixture "$tmp"
    plugin="${tmp}/data/noctalia/plugins/familiar"
    case "$defect" in
      wrong-link)
        mkdir -p "${tmp}/elsewhere"
        touch "${tmp}/elsewhere/plugin.toml"
        ln -sfn "${tmp}/elsewhere" "$plugin" ;;
      missing-manifest)
        rm "${tmp}/home/d/familiar/integrations/noctalia-plugin/plugin.toml" ;;
    esac
    set +e
    if [[ "$defect" == disabled ]]; then
      output=$(NOCTALIA_PLUGIN_LIST=$'khughitt/wali-panel [local] 1 enabled\nkhughitt/prism [local] 1 enabled\nkhughitt/resource-pressure-alert [local] 1 enabled\nkhughitt/familiar [local] 0.1.0 disabled' run_health "$tmp" --skip-systemd 2>&1)
    else
      output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
    fi
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "health accepted familiar plugin ${defect}"
    case "$defect" in
      wrong-link) [[ "$output" == *"wrong link target"* && "$output" == *"familiar"* ]] || fail "$output" ;;
      missing-manifest) [[ "$output" == *"missing or stale Noctalia plugin manifest: familiar"* ]] || fail "$output" ;;
      disabled) [[ "$output" == *"Noctalia plugin not enabled: khughitt/familiar"* ]] || fail "$output" ;;
    esac
  done
}

test_resource_alert_health_failures() {
  local tmp output exit_status defect plugin
  for defect in wrong-link stale-in-tree-link missing-manifest stale-manifest disabled; do
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
    prepare_health_fixture "$tmp"
    plugin="${tmp}/data/noctalia/plugins/resource-pressure-alert"
    case "$defect" in
      wrong-link|missing-manifest|stale-manifest)
        rm "$plugin"
        mkdir -p "$plugin"
        if [[ "$defect" == wrong-link ]]; then touch "$plugin/plugin.toml"; fi
        if [[ "$defect" == stale-manifest ]]; then touch "$plugin/manifest.json"; fi ;;
      stale-in-tree-link)
        mkdir -p "${tmp}/in-tree-resource-alert"
        touch "${tmp}/in-tree-resource-alert/plugin.toml"
        ln -sfn "${tmp}/in-tree-resource-alert" "$plugin" ;;
    esac
    set +e
    if [[ "$defect" == disabled ]]; then
      output=$(NOCTALIA_PLUGIN_LIST=$'khughitt/wali-panel [local] 1 enabled\nkhughitt/prism [local] 1 enabled\nkhughitt/resource-pressure-alert-other [local] 1 enabled' run_health "$tmp" --skip-systemd 2>&1)
    else
      output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
    fi
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "health accepted resource alert ${defect}"
    case "$defect" in
      wrong-link|stale-in-tree-link) [[ "$output" == *"not a symlink"* || "$output" == *"wrong link target"* ]] || fail "$output" ;;
      missing-manifest|stale-manifest) [[ "$output" == *"missing or stale Noctalia plugin manifest: resource-pressure-alert"* ]] || fail "$output" ;;
      disabled) [[ "$output" == *"Noctalia plugin not enabled: khughitt/resource-pressure-alert"* ]] || fail "$output" ;;
    esac
  done
}

test_dotfiles_health_skips_prism_when_unconfigured() {
  local tmp
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  prepare_health_fixture "$tmp"

  PRISM_DOCTOR_STATUS=1 run_health "$tmp" --skip-systemd >/dev/null

  rm -rf "$tmp"
}

test_dotfiles_health_fails_missing_noctalia_config() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  run_setup "$tmp" --link-only --headless >/dev/null
  run_setup "$tmp" --link-only --only noctalia-plugins >/dev/null

  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted missing Noctalia config"
  [[ "$output" == *"${tmp}/config/noctalia/config.toml"* ]] || \
    fail "health did not report the missing Noctalia config: ${output}"
}

test_dotfiles_health_fails_wrong_noctalia_plugin_link() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/wrong-wali"
  touch "${tmp}/wrong-wali/plugin.toml"
  prepare_health_fixture "$tmp"
  rm "${tmp}/data/noctalia/plugins/wali-panel"
  ln -s "${tmp}/wrong-wali" "${tmp}/data/noctalia/plugins/wali-panel"

  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted the wrong Wali plugin link"
  [[ "$output" == *"wrong link target"* && "$output" == *"wali-panel"* ]] || \
    fail "health did not identify the wrong Wali plugin link: ${output}"
}

test_dotfiles_health_fails_stale_noctalia_plugin_manifest() {
  local tmp output exit_status prism_source
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  prism_source="${tmp}/home/d/prism/integrations/noctalia-plugin"
  rm "${prism_source}/plugin.toml"
  touch "${prism_source}/manifest.json"

  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted a stale Prism v4 manifest"
  [[ "$output" == *"prism"* ]] || \
    fail "health did not identify the stale Prism manifest: ${output}"
}

test_dotfiles_health_fails_when_wali_plugin_is_not_enabled() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"

  set +e
  output=$(NOCTALIA_PLUGIN_LIST='khughitt/prism [local] 1.0.0 enabled' \
    run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted disabled Wali plugin state"
  [[ "$output" == *"wali-panel"* ]] || \
    fail "health did not identify the disabled Wali plugin: ${output}"
}

test_dotfiles_health_fails_when_prism_plugin_is_not_enabled() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"

  set +e
  output=$(NOCTALIA_PLUGIN_LIST='khughitt/wali-panel [local] 1.0.0 enabled' \
    run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted disabled Prism plugin state"
  [[ "$output" == *"prism"* ]] || \
    fail "health did not identify the disabled Prism plugin: ${output}"
}

test_dotfiles_health_fails_when_plugin_list_is_unavailable() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"

  set +e
  output=$(NOCTALIA_PLUGIN_LIST_STATUS=69 run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted unavailable Noctalia plugin IPC"
  [[ "$output" == *"Noctalia"* && "$output" == *"plugin"* ]] || \
    fail "health did not identify unavailable Noctalia plugin IPC: ${output}"
}

test_dotfiles_health_reads_long_noctalia_listings() {
  local tmp output plugins templates
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  # Longer than a pipe holds, with every wanted line first.
  plugins=$(printf 'khughitt/%s [local] 1.0.0 enabled\n' \
    wali-panel prism resource-pressure-alert familiar
    printf 'other/plugin-%04d [community] 1.0.0 disabled\n' {1..2500})
  templates=$(printf '  %s user\n' glow nvim claude codex lsd fzf fastfetch
    printf '  template-%04d builtin with a long description\n' {1..2500})
  (( ${#plugins} > 65536 && ${#templates} > 65536 )) || fail "the listings fit in a pipe"

  output=$(NOCTALIA_PLUGIN_LIST="$plugins" NOCTALIA_TEMPLATE_LIST="$templates" \
    run_health "$tmp" --skip-systemd 2>&1) || \
    fail "health rejected enabled plugins and templates in long listings: ${output}"
}

test_dotfiles_health_offline_flag_skips_only_plugin_ipc() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/wrong-wali"
  touch "${tmp}/wrong-wali/plugin.toml"
  prepare_health_fixture "$tmp"

  set +e
  output=$(NOCTALIA_PLUGIN_LIST='other/plugin [local] 1.0.0 disabled' \
    run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "live health accepted disabled plugin state"

  output=$(NOCTALIA_PLUGIN_LIST='other/plugin [local] 1.0.0 disabled' \
    run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "offline health rejected valid static plugin topology: ${output}"
  [[ "$output" == *"[OK]"* && "$output" == *"live Noctalia plugin check"* ]] || \
    fail "offline health did not report the explicit plugin IPC skip: ${output}"

  rm "${tmp}/data/noctalia/plugins/wali-panel"
  ln -s "${tmp}/wrong-wali" "${tmp}/data/noctalia/plugins/wali-panel"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "offline health skipped the wrong Wali plugin link"
  [[ "$output" == *"wrong link target"* && "$output" == *"wali-panel"* ]] || \
    fail "offline health did not identify the wrong Wali plugin link: ${output}"
}

test_dotfiles_health_skips_noctalia_on_macos() {
  local tmp output exit_status noctalia_log
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  noctalia_log="${tmp}/noctalia.log"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  run_setup "$tmp" --link-only --macos \
    --only ssh-known-hosts,shell,common-config,app-config >/dev/null
  printf '#!/usr/bin/env bash\nprintf "called\\n" >> "$NOCTALIA_LOG"\nexit 99\n' \
    > "${tmp}/bin/noctalia"
  printf '#!/usr/bin/env bash\nprintf "Darwin\\n"\n' > "${tmp}/bin/uname"
  chmod +x "${tmp}/bin/noctalia" "${tmp}/bin/uname"

  set +e
  output=$(NOCTALIA_LOG="$noctalia_log" run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status == 0 )) || \
    fail "health rejected a supported macOS headless setup: ${output}"
  [[ ! -e "$noctalia_log" ]] || fail "health ran Noctalia on macOS"
}

test_dotfiles_health_fails_wrong_prism_link_without_running_doctor() {
  local tmp output exit_status doctor_log
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  doctor_log="${tmp}/doctor.log"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  prepare_health_fixture "$tmp"
  mkdir -p "${tmp}/config/wali"
  ln -s "${repo_root}/wali/titan/config.toml" "${tmp}/config/wali/config.toml"
  link_titan_hostkit_policies "$tmp"
  link_titan_manifest "$tmp"
  ln -s "${repo_root}/prism/europa" "${tmp}/config/prism"

  set +e
  output=$(PRISM_TEST_HOSTNAME=titan PRISM_DOCTOR_LOG="$doctor_log" \
    run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  [[ "$exit_status" -ne 0 ]] || fail "health accepted the wrong Prism config link"
  [[ "$output" == *"wrong link target"* ]] || fail "health did not explain wrong Prism config link"
  [[ ! -e "$doctor_log" ]] || fail "health ran doctor after rejecting the Prism config link"

  rm -rf "$tmp"
}

test_dotfiles_health_fails_unknown_host_dangling_prism_marker_without_doctor() {
  local tmp output exit_status doctor_log
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  doctor_log="${tmp}/doctor.log"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  prepare_health_fixture "$tmp"
  ln -s "${tmp}/missing-prism-config" "${tmp}/config/prism"

  set +e
  output=$(PRISM_DOCTOR_LOG="$doctor_log" run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  [[ "$exit_status" -ne 0 ]] || fail "health accepted a dangling Prism marker on an unknown host"
  [[ "$output" == *"broken link"* ]] || fail "health did not explain dangling Prism marker"
  [[ ! -e "$doctor_log" ]] || fail "health ran doctor after rejecting a dangling Prism marker"

  rm -rf "$tmp"
}

test_dotfiles_health_fails_unknown_host_wrong_prism_marker_without_doctor() {
  local tmp output exit_status doctor_log
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  doctor_log="${tmp}/doctor.log"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  prepare_health_fixture "$tmp"
  ln -s "${repo_root}/prism/europa" "${tmp}/config/prism"

  set +e
  output=$(PRISM_DOCTOR_LOG="$doctor_log" run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  [[ "$exit_status" -ne 0 ]] || fail "health accepted a wrong Prism marker on an unknown host"
  [[ "$output" == *"wrong link target"* ]] || fail "health did not explain wrong Prism marker"
  [[ ! -e "$doctor_log" ]] || fail "health ran doctor after rejecting a wrong Prism marker"

  rm -rf "$tmp"
}

test_dotfiles_health_ignores_brave_runtime_symlinks() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config/BraveSoftware/Brave-Browser" "${tmp}/data"

  prepare_health_fixture "$tmp"
  ln -s "${tmp}/missing-SingletonLock" "${tmp}/config/BraveSoftware/Brave-Browser/SingletonLock"
  ln -s "${tmp}/missing-SingletonCookie" "${tmp}/config/BraveSoftware/Brave-Browser/SingletonCookie"

  output=$(run_health "$tmp" --skip-systemd 2>&1)

  [[ "$output" != *"SingletonLock"* ]] || fail "health should ignore Brave SingletonLock"
  [[ "$output" != *"SingletonCookie"* ]] || fail "health should ignore Brave SingletonCookie"
  [[ "$output" != *"[WARN] broken symlinks under"* ]] || fail "health should not warn for ignored Brave symlinks"

  rm -rf "$tmp"
}

test_dotfiles_health_ignores_unmanaged_config_symlinks() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config/unmanaged-app" "${tmp}/data"

  prepare_health_fixture "$tmp"
  ln -s "${tmp}/missing-runtime-link" "${tmp}/config/unmanaged-app/runtime-link"

  output=$(run_health "$tmp" --skip-systemd 2>&1)

  [[ "$output" != *"unmanaged-app"* ]] || fail "health should ignore unmanaged config symlinks"
  [[ "$output" != *"[WARN] broken symlinks under"* ]] || fail "health should not scan all config symlinks"

  rm -rf "$tmp"
}

test_dotfiles_health_checks_enabled_user_timer() {
  local tmp mockbin systemctl_log
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mockbin="${tmp}/bin"
  systemctl_log="${tmp}/systemctl.log"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "$mockbin"

  prepare_health_fixture "$tmp"

  # systemctl enable writes this link with the unit's resolved path; the
  # fixture stands in for a host whose timer was enabled from ~/d/wali.
  mkdir -p "${tmp}/config/systemd/user/timers.target.wants"
  ln -s "${tmp}/home/d/wali/systemd/wali-rotate.timer" \
    "${tmp}/config/systemd/user/timers.target.wants/wali-rotate.timer"
  ln -s "${tmp}/home/d/hostkit/systemd/user/work-link.timer" \
    "${tmp}/config/systemd/user/timers.target.wants/work-link.timer"

  cat > "${mockbin}/systemctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$SYSTEMCTL_LOG"

if [[ "$*" == "--user is-enabled dropbox-ignore-flux.timer" ]]; then
  printf 'enabled\n'
  exit 0
fi

if [[ "$*" == "--user list-timers dropbox-ignore-flux.timer --no-pager" ]]; then
  printf 'NEXT LEFT LAST PASSED UNIT ACTIVATES\n'
  exit 0
fi

if [[ "$*" == "--user is-enabled work-link.timer" ]]; then
  printf 'enabled\n'
  exit 0
fi

if [[ "$*" == "--user list-timers work-link.timer --no-pager" ]]; then
  printf 'NEXT LEFT LAST PASSED UNIT ACTIVATES\n'
  exit 0
fi

if [[ "$*" == "--user is-enabled wali-rotate.timer" ]]; then
  printf 'enabled\n'
  exit 0
fi

if [[ "$*" == "--user list-timers wali-rotate.timer --no-pager" ]]; then
  printf 'NEXT LEFT LAST PASSED UNIT ACTIVATES\n'
  exit 0
fi

exit 64
EOF
  chmod +x "${mockbin}/systemctl"

  SYSTEMCTL_LOG="$systemctl_log" \
    PATH="${mockbin}:$PATH" \
    run_health "$tmp" >/dev/null

  rg -q -- '--user is-enabled dropbox-ignore-flux.timer' "$systemctl_log" || \
    fail "expected health to query timer enabled state"
  rg -q -- '--user list-timers dropbox-ignore-flux.timer --no-pager' "$systemctl_log" || \
    fail "expected health to query timer schedule"
  rg -q -- '--user is-enabled work-link.timer' "$systemctl_log" || \
    fail "expected health to query the work-link timer enabled state"
  rg -q -- '--user list-timers work-link.timer --no-pager' "$systemctl_log" || \
    fail "expected health to query the work-link timer schedule"
  rg -q -- '--user is-enabled wali-rotate.timer' "$systemctl_log" || \
    fail "expected health to query the wali timer enabled state"
  rg -q -- '--user list-timers wali-rotate.timer --no-pager' "$systemctl_log" || \
    fail "expected health to query the wali timer schedule"

  rm -rf "$tmp"
}

test_dotfiles_health_fails_stale_wali_timer_wants_link() {
  local tmp mockbin output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mockbin="${tmp}/bin"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "$mockbin" "${tmp}/stale"
  prepare_health_fixture "$tmp"
  # is-enabled says yes even when the wants link still points at a unit file
  # that moved; only the link target tells the two apart.
  cat > "${mockbin}/systemctl" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  "--user is-enabled "*) printf 'enabled\n'; exit 0 ;;
  "--user list-timers "*) printf 'NEXT LEFT LAST PASSED UNIT ACTIVATES\n'; exit 0 ;;
esac
exit 64
EOF
  chmod +x "${mockbin}/systemctl"
  touch "${tmp}/stale/wali-rotate.timer"
  mkdir -p "${tmp}/config/systemd/user/timers.target.wants"
  ln -s "${tmp}/stale/wali-rotate.timer" \
    "${tmp}/config/systemd/user/timers.target.wants/wali-rotate.timer"
  ln -s "${tmp}/home/d/hostkit/systemd/user/work-link.timer" \
    "${tmp}/config/systemd/user/timers.target.wants/work-link.timer"

  set +e
  output=$(PATH="${mockbin}:$PATH" run_health "$tmp" 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a stale wali timer wants link"
  [[ "$output" == *"wrong link target"* && "$output" == *"timers.target.wants/wali-rotate.timer"* ]] || \
    fail "health did not identify the stale wants link: ${output}"
}

# Retention's timer belongs to its approved host packet: setup links it, never
# enables it, and health reports a linked, disabled timer as prepared.
install_retention_systemctl() {
  install_gated_systemctl "$1" "$2" disabled
}

# Both hostkit timers that only an approved host packet enables: retention (git-index-retention)
# and convergence (git-index-health), each with its own state.
install_gated_systemctl() {
  local tmp="$1" retention="$2" convergence="$3"
  cat > "${tmp}/bin/systemctl" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "\${SYSTEMCTL_LOG:-/dev/null}"
state_of() {
  case "\$1" in
    git-index-retention.*) printf '%s' "${retention}" ;;
    git-index-health.*) printf '%s' "${convergence}" ;;
  esac
}
case "\$*" in
  "--user is-enabled git-index-retention.timer" | "--user is-enabled git-index-health.timer")
    [[ "\$(state_of "\$3")" == enabled* ]] && { printf 'enabled\n'; exit 0; }
    printf 'disabled\n'; exit 1 ;;
  "--user is-failed --quiet git-index-retention.service" | "--user is-failed --quiet git-index-health.service")
    [[ "\$(state_of "\$4")" == enabled-failed ]] && exit 0
    exit 1 ;;
  "--user is-active --quiet git-index-retention.timer" | "--user is-active --quiet git-index-health.timer")
    [[ "\$(state_of "\$4")" == enabled-inactive ]] && exit 3
    exit 0 ;;
  "--user list-timers git-index-retention.timer --no-pager" | "--user list-timers git-index-health.timer --no-pager")
    [[ "\$(state_of "\$3")" == enabled-unqueryable ]] && exit 1
    printf 'NEXT LEFT LAST PASSED UNIT ACTIVATES\n'; exit 0 ;;
  "--user is-enabled "*) printf 'enabled\n'; exit 0 ;;
  "--user list-timers "*) printf 'NEXT LEFT LAST PASSED UNIT ACTIVATES\n'; exit 0 ;;
  "--user daemon-reload" | "--user enable --now "*) exit 0 ;;
esac
exit 64
EOF
  chmod +x "${tmp}/bin/systemctl"
}

prepare_retention_health_fixture() {
  local tmp="$1" state="$2"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/bin"
  prepare_health_fixture "$tmp"
  install_retention_systemctl "$tmp" "$state"
  mkdir -p "${tmp}/config/systemd/user/timers.target.wants"
  ln -s "${tmp}/home/d/wali/systemd/wali-rotate.timer" \
    "${tmp}/config/systemd/user/timers.target.wants/wali-rotate.timer"
  ln -s "${tmp}/home/d/hostkit/systemd/user/work-link.timer" \
    "${tmp}/config/systemd/user/timers.target.wants/work-link.timer"
  if [[ "$state" == enabled* ]]; then
    ln -s "${tmp}/home/d/hostkit/systemd/user/git-index-retention.timer" \
      "${tmp}/config/systemd/user/timers.target.wants/git-index-retention.timer"
  fi
}

# The packing job runs on the one host its unit names. The fake git answers the loose
# count, so no case reads the live records repository.
test_dotfiles_health_judges_records_packing_on_its_host() {
  local tmp state loose expire expected output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_retention_health_fixture "$tmp" disabled
  cat > "${tmp}/bin/git" <<EOF
#!/usr/bin/env bash
case "\$*" in
  "-C /mnt/ssd/records count-objects") ;;
  "-C /mnt/ssd/records config --get gc.pruneExpire")
    expire=\$(< "${tmp}/expire"); [[ -n "\$expire" ]] || exit 1; printf '%s\n' "\$expire"; exit 0 ;;
  *) exec /usr/bin/git "\$@" ;;
esac
loose=\$(< "${tmp}/loose")
case "\$loose" in
  unreadable) echo "fatal: cannot change to records" >&2; exit 128 ;;
  partial) echo "error: unable to open object directory" >&2; echo "3 objects, 1 kilobytes"; exit 0 ;;
esac
printf '%s objects, 1 kilobytes\n' "\$loose"
EOF
  mv "${tmp}/bin/systemctl" "${tmp}/bin/systemctl-other"
  cat > "${tmp}/bin/systemctl" <<EOF
#!/usr/bin/env bash
state=\$(< "${tmp}/state")
case "\$*" in
  "--user is-enabled records-pack.timer") [[ "\$state" != disabled ]] ;;
  "--user is-active --quiet records-pack.timer") [[ "\$state" != inactive ]] ;;
  "--user is-failed --quiet records-pack.service") [[ "\$state" == failed ]] ;;
  *) exec "${tmp}/bin/systemctl-other" "\$@" ;;
esac
EOF
  chmod +x "${tmp}/bin/git" "${tmp}/bin/systemctl"

  while IFS='|' read -r state loose expire expected; do
    print -r -- "$state" > "${tmp}/state"
    print -r -- "$loose" > "${tmp}/loose"
    print -r -- "$expire" > "${tmp}/expire"
    output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" 2>&1 </dev/null) || true
    [[ "$output" == *"$expected"* ]] || \
      fail "records packing ${state} with ${loose} loose objects: expected '${expected}' in: ${output}"
    [[ "$output" == *"Health check failed"* || "$output" == *"Health check passed"* ]] || \
      fail "records packing ${state} with ${loose} loose objects stopped health early: ${output}"
  done <<'EOF'
ready|6700|never|[OK] records loose objects: 6700, limit 6700
ready|6701|never|[FAIL] records packing is overdue: 6701 loose objects, limit 6700
ready|unreadable|never|[FAIL] records loose objects could not be counted: fatal: cannot change to records
ready|partial|never|[FAIL] records loose objects could not be counted: error: unable to open object directory
ready|10|never|[OK] records repository keeps unreachable objects
ready|10||[FAIL] records repository lets Git expire packed unreachable objects
ready|10|2.weeks.ago|[FAIL] records repository lets Git expire packed unreachable objects
disabled|10|never|[FAIL] records-pack.timer is not enabled and active
inactive|10|never|[FAIL] records-pack.timer is not enabled and active
failed|10|never|[FAIL] records-pack.service failed
EOF

  output=$(run_health "$tmp" 2>&1) || fail "health failed on a host without the packing job: ${output}"
  [[ "$output" != *"records loose objects"* && "$output" != *"records-pack.timer is not"* ]] || \
    fail "health judged records packing on another host: ${output}"
}

test_setup_links_retention_units_without_enabling_them() {
  local tmp unit output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/bin"
  install_retention_systemctl "$tmp" disabled

  SYSTEMCTL_LOG="${tmp}/systemctl.log" \
    run_setup "$tmp" --link-only --headless --only systemd --enable-user-timers >/dev/null

  for unit in git-index-retention.service git-index-retention.timer; do
    [[ "$(readlink "${tmp}/config/systemd/user/${unit}")" == \
        "${tmp}/home/d/hostkit/systemd/user/${unit}" ]] || \
      fail "expected ${unit} to point into the hostkit checkout"
  done
  rg -q -- 'enable --now obs-index.timer' "${tmp}/systemctl.log" || \
    fail "expected setup to enable the other user timers"
  ! rg -q -- 'git-index-retention' "${tmp}/systemctl.log" || \
    fail "setup must leave retention activation to its approved host packet"
  [[ ! -e "${tmp}/config/systemd/user/timers.target.wants/git-index-retention.timer" ]] || \
    fail "setup must not enable the retention timer"

  output=$(run_setup "$tmp" --dry-run --link-only --headless --only systemd --enable-user-timers)
  [[ "$output" == *"enable --now obs-index.timer"* ]] || \
    fail "expected dry-run to plan the other timers: ${output}"
  [[ "$output" != *"enable --now git-index-retention"* ]] || \
    fail "dry-run must not plan retention activation"
}

test_dotfiles_health_reports_disabled_retention_as_prepared() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_retention_health_fixture "$tmp" disabled

  output=$(SYSTEMCTL_LOG="${tmp}/systemctl.log" run_health "$tmp" 2>&1) || \
    fail "health should accept linked, disabled retention: ${output}"
  [[ "$output" == *"prepared, awaiting host approval: git-index-retention.timer"* ]] || \
    fail "health did not report retention as prepared: ${output}"
  [[ "$output" == *"manifest: install-linux.toml"* ]] || \
    fail "health did not check the install-linux.toml manifest: ${output}"
  ! rg -q -- 'is-failed' "${tmp}/systemctl.log" || \
    fail "health should not judge runs of a timer that is not enabled"
}

test_dotfiles_health_fails_a_retention_unit_outside_the_hostkit_checkout() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_retention_health_fixture "$tmp" disabled
  mkdir -p "${tmp}/elsewhere"
  touch "${tmp}/elsewhere/git-index-retention.timer"
  ln -sfn "${tmp}/elsewhere/git-index-retention.timer" \
    "${tmp}/config/systemd/user/git-index-retention.timer"

  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a retention timer outside the hostkit checkout"
  [[ "$output" == *"refuse"$'\t'"${tmp}/config/systemd/user/git-index-retention.timer"* ]] || \
    fail "health did not name the wrong retention link: ${output}"
}

test_dotfiles_health_does_not_call_missing_retention_links_prepared() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_retention_health_fixture "$tmp" disabled
  rm "${tmp}/config/systemd/user/git-index-retention.timer"

  set +e
  output=$(run_health "$tmp" 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a missing retention timer link"
  [[ "$output" == *"create"$'\t'"${tmp}/config/systemd/user/git-index-retention.timer"* ]] || \
    fail "health did not name the missing retention link: ${output}"
  [[ "$output" != *"prepared, awaiting host approval: git-index-retention.timer"* ]] || \
    fail "health called retention prepared without its links: ${output}"
}

test_dotfiles_health_reports_retention_prepared_beside_unrelated_failures() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_retention_health_fixture "$tmp" disabled
  rm "${tmp}/config/systemd/user/familiar-reap.service"

  set +e
  output=$(run_health "$tmp" 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a missing familiar-reap link"
  [[ "$output" == *"prepared, awaiting host approval: git-index-retention.timer"* ]] || \
    fail "an unrelated failure hid the retention state: ${output}"
}

test_dotfiles_health_checks_an_enabled_retention_timer() {
  local tmp state output exit_status
  for state in enabled enabled-failed enabled-unqueryable enabled-inactive disabled-with-wants; do
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    if [[ "$state" == disabled-with-wants ]]; then
      prepare_retention_health_fixture "$tmp" enabled
      install_retention_systemctl "$tmp" disabled
    else
      prepare_retention_health_fixture "$tmp" "$state"
    fi

    set +e
    output=$(run_health "$tmp" 2>&1)
    exit_status=$?
    set -e
    [[ "$output" != *"prepared, awaiting host approval: git-index-retention.timer"* ]] || \
      fail "${state}: an enabled retention timer is not merely prepared: ${output}"
    [[ "$output" != *"coverage"* && "$output" != *"pruned"* ]] || \
      fail "${state}: health must not claim peer coverage or cleanup: ${output}"
    case "$state" in
      enabled)
        (( exit_status == 0 )) || fail "health rejected a healthy enabled retention timer: ${output}"
        [[ "$output" == *"systemd user timer is enabled: git-index-retention.timer"* ]] || \
          fail "health did not report the enabled retention timer: ${output}" ;;
      enabled-failed)
        (( exit_status != 0 )) || fail "health accepted a failed retention run"
        [[ "$output" == *"journalctl --user -u git-index-retention.service"* ]] || \
          fail "health did not name the retention journal: ${output}" ;;
      enabled-inactive)
        (( exit_status != 0 )) || fail "health accepted an enabled retention timer that is not active"
        [[ "$output" == *"git-index-retention.timer is not active"* ]] || \
          fail "health did not report the inactive retention timer: ${output}" ;;
      enabled-unqueryable)
        (( exit_status != 0 )) || fail "health accepted an unqueryable retention timer"
        [[ "$output" == *"could not be queried: git-index-retention.timer"* ]] || \
          fail "health did not report the unqueryable retention timer: ${output}" ;;
      disabled-with-wants)
        (( exit_status != 0 )) || fail "health accepted a wants link the manager does not enable"
        [[ "$output" == *"not enabled: git-index-retention.timer"* ]] || \
          fail "health did not report the unenabled retention wants link: ${output}" ;;
    esac
  done
}

# Convergence's timer, like retention's, belongs to its approved host packet, and
# once enabled it is ready only beside an enabled, healthy retention timer.
prepare_convergence_health_fixture() {
  local tmp="$1" convergence="$2" retention="$3"
  prepare_retention_health_fixture "$tmp" "$retention"
  install_gated_systemctl "$tmp" "$retention" "$convergence"
  if [[ "$convergence" == enabled* ]]; then
    ln -s "${tmp}/home/d/hostkit/systemd/user/git-index-health.timer" \
      "${tmp}/config/systemd/user/timers.target.wants/git-index-health.timer"
  fi
}

test_setup_links_convergence_units_without_enabling_them() {
  local tmp unit output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/bin"
  install_gated_systemctl "$tmp" disabled disabled

  SYSTEMCTL_LOG="${tmp}/systemctl.log" \
    run_setup "$tmp" --link-only --headless --only systemd --enable-user-timers >/dev/null

  for unit in git-index-health.service git-index-health.timer; do
    [[ "$(readlink "${tmp}/config/systemd/user/${unit}")" == \
        "${tmp}/home/d/hostkit/systemd/user/${unit}" ]] || \
      fail "expected ${unit} to point into the hostkit checkout"
  done
  rg -q -- 'enable --now obs-index.timer' "${tmp}/systemctl.log" || \
    fail "expected setup to enable the other user timers"
  ! rg -q -- 'git-index-health' "${tmp}/systemctl.log" || \
    fail "setup must leave convergence activation to its approved host packet"
  [[ ! -e "${tmp}/config/systemd/user/timers.target.wants/git-index-health.timer" ]] || \
    fail "setup must not enable the convergence timer"

  output=$(run_setup "$tmp" --dry-run --link-only --headless --only systemd --enable-user-timers)
  [[ "$output" == *"enable --now obs-index.timer"* ]] || \
    fail "expected dry-run to plan the other timers: ${output}"
  [[ "$output" != *"enable --now git-index-health"* ]] || \
    fail "dry-run must not plan convergence activation"
}

test_dotfiles_health_reports_disabled_convergence_as_prepared() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_convergence_health_fixture "$tmp" disabled disabled

  output=$(SYSTEMCTL_LOG="${tmp}/systemctl.log" run_health "$tmp" 2>&1) || \
    fail "health should accept linked, disabled convergence: ${output}"
  [[ "$output" == *"prepared, awaiting host approval: git-index-health.timer"* ]] || \
    fail "health did not report convergence as prepared: ${output}"
  [[ "$output" == *"manifest: install-linux.toml"* ]] || \
    fail "health did not check the install-linux.toml manifest: ${output}"
  ! rg -q -- 'is-failed --quiet git-index-health' "${tmp}/systemctl.log" || \
    fail "health should not judge runs of a convergence timer that is not enabled"
}

test_dotfiles_health_does_not_call_missing_convergence_links_prepared() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_convergence_health_fixture "$tmp" disabled disabled
  rm "${tmp}/config/systemd/user/git-index-health.timer"

  set +e
  output=$(run_health "$tmp" 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a missing convergence timer link"
  [[ "$output" == *"create"$'\t'"${tmp}/config/systemd/user/git-index-health.timer"* ]] || \
    fail "health did not name the missing convergence link: ${output}"
  [[ "$output" != *"prepared, awaiting host approval: git-index-health.timer"* ]] || \
    fail "health called convergence prepared without its links: ${output}"
  [[ "$output" == *"prepared, awaiting host approval: git-index-retention.timer"* ]] || \
    fail "a missing convergence link hid the retention state: ${output}"
}

test_dotfiles_health_checks_an_enabled_convergence_timer() {
  local tmp pair convergence retention output exit_status
  for pair in enabled:enabled enabled:disabled enabled:enabled-failed enabled:enabled-inactive \
      enabled:disabled-with-wants enabled-failed:enabled enabled-inactive:enabled \
      enabled-unqueryable:enabled disabled-with-wants:enabled; do
    convergence="${pair%%:*}"
    retention="${pair#*:}"
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    if [[ "$convergence" == disabled-with-wants ]]; then
      prepare_convergence_health_fixture "$tmp" enabled "$retention"
      install_gated_systemctl "$tmp" "$retention" disabled
    elif [[ "$retention" == disabled-with-wants ]]; then
      prepare_convergence_health_fixture "$tmp" "$convergence" enabled
      install_gated_systemctl "$tmp" disabled "$convergence"
    else
      prepare_convergence_health_fixture "$tmp" "$convergence" "$retention"
    fi

    set +e
    output=$(run_health "$tmp" 2>&1)
    exit_status=$?
    set -e
    [[ "$output" != *"prepared, awaiting host approval: git-index-health.timer"* ]] || \
      fail "${pair}: an enabled convergence timer is not merely prepared: ${output}"
    [[ "$output" != *"coverage"* && "$output" != *"converged"* ]] || \
      fail "${pair}: health must not claim convergence coverage: ${output}"
    case "$pair" in
      enabled:enabled)
        (( exit_status == 0 )) || fail "health rejected healthy enabled convergence and retention: ${output}"
        [[ "$output" == *"systemd user timer is enabled: git-index-health.timer"* ]] || \
          fail "health did not report the enabled convergence timer: ${output}"
        [[ "$output" == *"link: ${tmp}/config/systemd/user/timers.target.wants/git-index-health.timer"* ]] || \
          fail "health did not check the convergence wants link: ${output}" ;;
      enabled:disabled | enabled:disabled-with-wants | enabled:enabled-failed | enabled:enabled-inactive)
        (( exit_status != 0 )) || fail "${pair}: health accepted convergence without ready retention"
        [[ "$output" == *"git-index-health.timer is enabled without ready retention"* ]] || \
          fail "${pair}: health did not report the missing retention readiness: ${output}" ;;
      enabled-failed:enabled)
        (( exit_status != 0 )) || fail "health accepted a failed convergence run"
        [[ "$output" == *"journalctl --user -u git-index-health.service"* ]] || \
          fail "health did not name the convergence journal: ${output}" ;;
      enabled-inactive:enabled)
        (( exit_status != 0 )) || fail "health accepted an enabled convergence timer that is not active"
        [[ "$output" == *"git-index-health.timer is not active"* ]] || \
          fail "health did not report the inactive convergence timer: ${output}" ;;
      enabled-unqueryable:enabled)
        (( exit_status != 0 )) || fail "health accepted an unqueryable convergence timer"
        [[ "$output" == *"could not be queried: git-index-health.timer"* ]] || \
          fail "health did not report the unqueryable convergence timer: ${output}" ;;
      disabled-with-wants:enabled)
        (( exit_status != 0 )) || fail "health accepted a convergence wants link the manager does not enable"
        [[ "$output" == *"not enabled: git-index-health.timer"* ]] || \
          fail "health did not report the unenabled convergence wants link: ${output}" ;;
    esac
  done
}

test_dotfiles_health_validates_the_convergence_wants_link() {
  local tmp kind output exit_status wants
  for kind in outside dangling; do
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    prepare_convergence_health_fixture "$tmp" enabled enabled
    wants="${tmp}/config/systemd/user/timers.target.wants/git-index-health.timer"
    mkdir -p "${tmp}/elsewhere"
    [[ "$kind" == outside ]] && touch "${tmp}/elsewhere/git-index-health.timer"
    ln -sfn "${tmp}/elsewhere/git-index-health.timer" "$wants"

    set +e
    output=$(run_health "$tmp" 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "${kind}: health accepted a bad convergence wants link"
    case "$kind" in
      outside)
        [[ "$output" == *"wrong link target: ${wants}"* ]] || \
          fail "health did not name the convergence wants link outside hostkit: ${output}" ;;
      dangling)
        [[ "$output" == *"broken link: ${wants}"* ]] || \
          fail "health did not name the dangling convergence wants link: ${output}" ;;
    esac
    [[ "$output" != *"prepared, awaiting host approval: git-index-health.timer"* ]] || \
      fail "${kind}: a wanted convergence timer is not merely prepared: ${output}"
    [[ "$output" == *"systemd user timer is enabled: git-index-health.timer"* ]] || \
      fail "${kind}: health stopped checking the wanted convergence timer: ${output}"
  done
}

test_dotfiles_health_fails_a_convergence_unit_outside_the_hostkit_checkout() {
  local tmp unit output exit_status
  for unit in git-index-health.service git-index-health.timer; do
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    prepare_convergence_health_fixture "$tmp" disabled disabled
    mkdir -p "${tmp}/elsewhere"
    touch "${tmp}/elsewhere/${unit}"
    ln -sfn "${tmp}/elsewhere/${unit}" "${tmp}/config/systemd/user/${unit}"

    set +e
    output=$(run_health "$tmp" 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "health accepted ${unit} outside the hostkit checkout"
    [[ "$output" == *"refuse"$'\t'"${tmp}/config/systemd/user/${unit}"* ]] || \
      fail "health did not name the wrong ${unit} link: ${output}"
    [[ "$output" != *"prepared, awaiting host approval: git-index-health.timer"* ]] || \
      fail "health called convergence prepared with ${unit} outside hostkit: ${output}"
  done
}

test_noctalia_v5_config_is_installed_and_validated() {
  local tmp output templates
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/cache" "${tmp}/data" "${tmp}/state"

  run_setup "$tmp" --link-only --only app-config >/dev/null

  [[ -L "${tmp}/config/noctalia/config.toml" ]] || \
    fail "expected linked Noctalia config"
  [[ -L "${tmp}/config/noctalia/templates" ]] || \
    fail "expected linked Noctalia templates"
  [[ -L "${tmp}/config/noctalia/templates.toml" ]] || \
    fail "expected linked Noctalia template config"
  [[ -L "${tmp}/config/noctalia/palettes/Glow.json" ]] || \
    fail "expected linked Noctalia Glow palette"
  [[ ! -e "${tmp}/config/noctalia/plugins" ]] || \
    fail "setup should not create Noctalia v4 plugin links"
  [[ "$(readlink "${tmp}/config/autostart/nm-applet.desktop")" == "${repo_root}/autostart/nm-applet.desktop" ]] || \
    fail "expected the nm-applet autostart override to point into the repository"

  output=$(HOME="${tmp}/home" XDG_CONFIG_HOME="${tmp}/config" \
    XDG_CACHE_HOME="${tmp}/cache" XDG_STATE_HOME="${tmp}/state" \
    noctalia config validate "${tmp}/config/noctalia" 2>&1) || \
    fail "installed Noctalia v5 config should validate: ${output}"
  [[ "$output" != *WARN* && "$output" != *ERROR* ]] || \
    fail "installed Noctalia config emitted a warning or error: ${output}"

  templates=$(HOME="${tmp}/home" \
    XDG_CONFIG_HOME="${tmp}/config" \
    XDG_CACHE_HOME="${tmp}/cache" \
    XDG_STATE_HOME="${tmp}/state" \
    noctalia theme --list-templates 2>/dev/null) || \
    fail "Noctalia should load the installed template config"
  for id in glow nvim claude codex lsd fzf fastfetch prism; do
    print -r -- "$templates" | \
      rg -q "^[[:space:]]+${id}[[:space:]]+user([[:space:]]|$)" || \
      fail "Noctalia should register the ${id} user template"
  done
  for retired in ohai ohai_toasts; do
    ! print -r -- "$templates" | \
      rg -q "^[[:space:]]+${retired}[[:space:]]+user([[:space:]]|$)" || \
      fail "Noctalia should not register the retired ${retired} user template"
  done

  rm -rf "$tmp"
}

test_setup_renders_the_theme_when_the_output_is_empty() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(PRISM_TEST_HOSTNAME=titan \
    run_setup "$tmp" --dry-run --link-only --only graphical-config)

  [[ "$output" == *"noctalia msg templates-apply"* ]] || \
    fail "graphical setup leaves the generated theme output empty:
${output}"
}

test_setup_names_the_theme_command_when_noctalia_is_down() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(PRISM_TEST_HOSTNAME=titan NOCTALIA_TEST_THEME_MODE_STATUS=1 \
    run_setup "$tmp" --dry-run --link-only --only graphical-config)

  [[ "$output" == *"Run 'noctalia msg templates-apply' once it is up."* ]] || \
    fail "setup did not name the command that themes the machine:
${output}"
}

test_setup_graphical_config_hands_material_ownership_to_prism() {
  local tmp output config
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(PRISM_TEST_HOSTNAME=titan \
    run_setup "$tmp" --dry-run --link-only --only graphical-config)

  [[ "$output" != *"quickshell/niri-glass"* ]] || \
    fail "graphical setup still plans the named Quickshell consumer"
  [[ "$output" != *"niri-glass.json"* ]] || \
    fail "graphical setup still plans the generated JSON consumer"
  [[ "$output" == *"NIRI_CONFIG=${repo_root}/niri/config.kdl"* ]] || \
    fail "pre-link Prism apply does not name the tracked niri config"
  [[ "$output" == *"prism.kdl"* ]] || \
    fail "graphical setup no longer links the generated Prism config"
  [[ "$output" == *"apply debug-backdrop"* ]] || \
    fail "graphical setup does not apply the debug backdrop sink"

  config="${repo_root}/niri/config.kdl"
  ! rg -q -F 'spawn-at-startup "qs" "-c" "niri-glass"' "$config" || \
    fail "niri still autostarts the legacy glass runtime"
  rg -q -F 'include "./prism.kdl"' "$config" || fail "missing Prism include"
  rg -q -F 'spawn-at-startup "~/.config/niri/scripts/prism-debug-backdrop-startup"' "$config" || \
    fail "niri does not restore the persisted debug backdrop"
  ! rg -q -F 'include "./materials.kdl"' "$config" || \
    fail "niri still includes the static material Prism now generates"
  [[ ! -e "${repo_root}/niri/materials.kdl" ]] || \
    fail "the static material file survived the ownership handoff"
  ! rg -q -F 'niri/niri-glass.json' "${repo_root}/.gitignore" || \
    fail ".gitignore still names the retired generated consumer"
}

test_setup_graphical_config_links_wali_config_for_known_host() {
  local tmp output shadow entry
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  output=$(PRISM_TEST_HOSTNAME=titan \
    run_setup "$tmp" --dry-run --link-only --only graphical-config)
  [[ "$output" == *"${repo_root}/wali/titan/config.toml"* ]] || \
    fail "graphical setup does not link the titan wali config"

  # Dry-run skips Prism directory creation, so the unknown host needs a
  # prism/<host> that exists. It gets one in a shadow of the tree under the
  # test's tmpdir, never in the repository: dotfiles-health reads prism/*/ as
  # the machine list, so a fixture leaked there by an interrupted run would be
  # reported as a machine.
  shadow="${tmp}/repo"
  mkdir -p "${shadow}/prism/wali-test"
  for entry in "${repo_root}"/*(DN); do
    [[ "${entry:t}" == prism || "${entry:t}" == .git ]] && continue
    ln -s "$entry" "${shadow}/${entry:t}"
  done
  ln -s "${repo_root}/prism/titan" "${shadow}/prism/titan"
  ln -s "${repo_root}/prism/europa" "${shadow}/prism/europa"
  output=$(PRISM_TEST_HOSTNAME=wali-test SETUP_ROOT="$shadow" \
    run_setup "$tmp" --dry-run --link-only --only graphical-config)
  [[ "$output" == *"No wali config for wali-test"* ]] || \
    fail "graphical setup does not explain a missing wali config: ${output}"
  [[ "$output" != *"Link source does not exist"* ]] || \
    fail "graphical setup aborted on a host without a wali config"
  [[ -z "$(print -l "${repo_root}"/prism/wali-test*(N))" ]] || \
    fail "the fake host fixture leaked into the repository"
}

test_clean_graphical_setup_creates_the_generated_theme_stubs() {
  local tmp fixture
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/bin" "$fixture/lib" "$fixture/feh" "$fixture/niri" \
    "$fixture/zathura" "$fixture/prism/titan" "$fixture/kitty" \
    "${tmp}/config" "${tmp}/bin" "${tmp}/home/d/prism/bin"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  cp "${repo_root}/niri/host_specific.sh" "$fixture/niri/"
  printf '// titan\n' > "$fixture/niri/host-titan.kdl"
  printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/home/d/prism/bin/prism"
  printf '#!/usr/bin/env bash\nprintf "titan\\n"\n' > "${tmp}/bin/hostname"
  printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/bin/niri"
  chmod +x "$fixture/setup.sh" "${tmp}/home/d/prism/bin/prism" \
    "$fixture/niri/host_specific.sh" "${tmp}/bin/hostname" "${tmp}/bin/niri"
  prepare_manifest_fixture "$tmp" "$fixture"

  run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" PATH="${tmp}/bin:$PATH" \
    bash "$fixture/setup.sh" --link-only --only graphical-config >/dev/null

  [[ -d "$fixture/prism/titan/contexts" ]] || \
    fail "clean graphical setup did not create the host contexts directory"
  [[ "$(readlink "${tmp}/state/niri/host.kdl")" == "$fixture/niri/host-titan.kdl" ]] || \
    fail "niri host selection did not land in per-machine state"
  [[ ! -e "$fixture/niri/host.kdl" ]] || \
    fail "host selection wrote a per-machine symlink into the shared tree"
  # -e follows the link, so a dangling one fails here
  [[ -e "$fixture/niri/prism.kdl" ]] || \
    fail "niri include points at a generated file that was never created"
  [[ -e "$fixture/kitty/prism-generated.conf" ]] || \
    fail "kitty include points at a generated file that was never created"
  # noctalia's output must leave the shared tree, or the two machines overwrite
  # each other's colours through the whole-directory ~/.config symlinks
  local entry tree_path
  for entry in "${DOTFILES_NOCTALIA_GENERATED[@]}"; do
    tree_path="$fixture/${entry%%:*}"
    [[ -L "$tree_path" ]] || \
      fail "generated theme output is not a symlink: ${entry%%:*}"
    [[ "$(readlink "$tree_path")" == "${tmp}/state/${entry##*:}" ]] || \
      fail "generated theme output does not point at per-machine state: ${entry%%:*}"
  done
  printf 'glass.ior: 1.3\n' > "${tmp}/config/prism/contexts/pinned-write.yaml"
  [[ -f "$fixture/prism/titan/contexts/pinned-write.yaml" ]] || \
    fail "context writes do not reach the host directory"
}

test_setup_continues_past_a_failing_phase() {
  local tmp fixture output rc
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/bin" "$fixture/lib" "$fixture/niri" \
    "$fixture/prism/titan" "$fixture/mime" "${tmp}/config" "${tmp}/bin" \
    "${tmp}/home/d/prism/bin"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  cp "${repo_root}/niri/host_specific.sh" "$fixture/niri/"
  printf '// titan\n' > "$fixture/niri/host-titan.kdl"
  printf '[Default Applications]\n' > "$fixture/mimeapps.list"
  # graphical-config fails here, and only here
  printf '#!/usr/bin/env bash\nexit 1\n' > "${tmp}/home/d/prism/bin/prism"
  printf '#!/usr/bin/env bash\nprintf "titan\\n"\n' > "${tmp}/bin/hostname"
  printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/bin/niri"
  chmod +x "$fixture/setup.sh" "${tmp}/home/d/prism/bin/prism" \
    "$fixture/niri/host_specific.sh" "${tmp}/bin/hostname" "${tmp}/bin/niri"
  prepare_manifest_fixture "$tmp" "$fixture"

  rc=0
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" PATH="${tmp}/bin:$PATH" \
    bash "$fixture/setup.sh" --link-only --only graphical-config,mime 2>&1) || rc=$?

  [[ "$rc" -ne 0 ]] || \
    fail "setup exited zero despite a failing phase"
  [[ "$output" == *"MIME links"* ]] || \
    fail "a phase after the failing one never ran"
  [[ -L "${tmp}/config/mimeapps.list" ]] || \
    fail "the phase after the failing one did no work"
  [[ "$output" == *"FAILED  graphical-config"* ]] || \
    fail "the summary does not name the failed phase"
  [[ "$output" == *"ok      mime"* ]] || \
    fail "the summary does not name the phases that succeeded"
}

test_preflight_reads_prism_sink_requirements() {
  local tmp fixture output rc
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/bin" "$fixture/lib" "${tmp}/home/d/prism/bin" \
    "${tmp}/home/d/prism/node_modules" "${tmp}/config" "${tmp}/bin"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  printf '{}\n' > "${tmp}/home/d/prism/package.json"
  # prism owns what its sinks need; preflight only relays what it says
  cat > "${tmp}/home/d/prism/bin/prism" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == requirements ]] || exit 64
if [[ -v DOTFILES_TEST_PARENT_ONLY || -v XDG_RUNTIME_DIR ]]; then
  printf 'requirements: unexpected test parent environment\n'
  exit 1
fi
if [[ "${PRISM_REQUIREMENTS_STATUS:-0}" -ne 0 ]]; then
  printf 'requirements: debug-backdrop: qs is not installed — install quickshell (extra/quickshell)\n'
  printf 'requirements: niri: this niri does not accept the material node — install niri-material\n'
  exit "$PRISM_REQUIREMENTS_STATUS"
fi
printf 'requirements: ok\n'
EOF
  chmod +x "$fixture/setup.sh" "${tmp}/home/d/prism/bin/prism"
  for command in niri noctalia; do
    printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/bin/${command}"
    chmod +x "${tmp}/bin/${command}"
  done

  rc=0
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" \
    PATH="${tmp}/bin:$PATH" PRISM_REQUIREMENTS_STATUS=1 \
    bash "$fixture/setup.sh" --link-only --only preflight 2>&1) || rc=$?
  [[ "$output" == *"MISSING  prism sink requirements"* ]] || \
    fail "preflight did not report prism's unmet requirements: ${output}"
  [[ "$output" == *"debug-backdrop: qs is not installed — install quickshell (extra/quickshell)"* ]] || \
    fail "preflight did not relay the sink's own line and fix: ${output}"
  [[ "$output" == *"niri: this niri does not accept the material node — install niri-material"* ]] || \
    fail "preflight relayed only the first unmet requirement: ${output}"
  [[ "$output" != *"quickshell (qs)"* && "$output" != *"installed niri accepts"* ]] || \
    fail "preflight still restates a requirement the sink declares: ${output}"

  rc=0
  output=$(DOTFILES_TEST_PARENT_ONLY=fake XDG_RUNTIME_DIR="${tmp}/runtime" \
    run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" PATH="${tmp}/bin:$PATH" \
    bash "$fixture/setup.sh" --link-only --check 2>&1) || rc=$?
  [[ "$output" == *"ok       prism sink requirements"* ]] || \
    fail "preflight did not report prism's requirements as met: ${output}"

  # without node_modules prism cannot run; the finding above already names that
  rm -r "${tmp}/home/d/prism/node_modules"
  rc=0
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" \
    PATH="${tmp}/bin:$PATH" PRISM_REQUIREMENTS_STATUS=1 \
    bash "$fixture/setup.sh" --link-only --only preflight 2>&1) || rc=$?
  [[ "$output" == *"MISSING  prism node dependencies"* ]] || \
    fail "preflight lost the node_modules finding: ${output}"
  [[ "$output" != *"prism sink requirements"* ]] || \
    fail "preflight asked prism for requirements without its dependencies: ${output}"
}

test_preflight_reports_every_unmet_prerequisite_without_mutating() {
  local tmp fixture output rc entries
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/bin" "$fixture/lib" "${tmp}/home/d/prism/bin" \
    "${tmp}/config" "${tmp}/bin"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  # a prism checkout with no node_modules, where setup.sh looks for it: the
  # tree that is never in git
  printf '{}\n' > "${tmp}/home/d/prism/package.json"
  printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/home/d/prism/bin/prism"
  chmod +x "$fixture/setup.sh" "${tmp}/home/d/prism/bin/prism"
  cp "${repo_root}/bin/prism" "$fixture/bin/prism"
  printf '#!/usr/bin/env bash\nprintf "titan\\n"\n' > "${tmp}/bin/hostname"
  chmod +x "${tmp}/bin/hostname"

  rc=0
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" PATH="${tmp}/bin:$PATH" \
    bash "$fixture/setup.sh" --headless --link-only --check 2>&1) || rc=$?

  [[ "$rc" -ne 0 ]] || \
    fail "--check exited zero with unmet prerequisites"
  # both findings must appear in one run, not one crash at a time
  [[ "$output" == *"MISSING  prism node dependencies"* ]] || \
    fail "preflight did not report the missing prism node_modules"
  [[ "$output" == *"MISSING  tasks registry"* ]] || \
    fail "preflight did not report the unpopulated tasks registry"
  [[ "$output" != *"MISSING  mindful environment"* ]] || \
    fail "v6 preflight must not require the v3 database password"
  [[ "$output" == *"MISSING  wali checkout"* ]] || \
    fail "preflight did not report the missing wali checkout"
  [[ "$output" == *"git clone git@github.com:khughitt/wali.git"* ]] || \
    fail "preflight reported the wali finding without naming its fix"
  [[ "$output" == *"npm ci --prefix"* ]] || \
    fail "preflight reported a finding without naming its fix"

  [[ ! -d "${tmp}/home/d/prism/node_modules" ]] || \
    fail "preflight installed prism dependencies"
  entries=("${tmp}/config"/*(N))
  (( ${#entries} == 0 )) || \
    fail "preflight wrote into the config directory: ${entries}"

  # outside --check the same findings are reported but do not fail the phase
  rc=0
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" PATH="${tmp}/bin:$PATH" \
    bash "$fixture/setup.sh" --headless --link-only --only preflight 2>&1) || rc=$?
  [[ "$rc" -eq 0 ]] || \
    fail "preflight findings failed a normal run: ${output}"
  [[ "$output" == *"MISSING  tasks registry"* ]] || \
    fail "a normal run did not report the preflight finding"
}

configure_prism_runtime() {
  local tmp="$1"
  mkdir -p "${tmp}/config/niri"
  ln -s "${repo_root}/prism/titan" "${tmp}/config/prism"
  mkdir -p "${tmp}/config/wali"
  ln -s "${repo_root}/wali/titan/config.toml" "${tmp}/config/wali/config.toml"
  link_titan_hostkit_policies "$tmp"
  link_titan_manifest "$tmp"
}

test_dotfiles_health_checks_wali_config_link() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/config/wali" "${tmp}/config/hostkit"
  prepare_health_fixture "$tmp"
  ln -s "${repo_root}/prism/titan" "${tmp}/config/prism"
  ln -s "${repo_root}/wali/europa/config.toml" "${tmp}/config/wali/config.toml"
  link_titan_hostkit_policies "$tmp"
  link_titan_manifest "$tmp"

  set +e
  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  [[ "$exit_status" -ne 0 ]] || fail "health accepted the wrong wali config link"
  [[ "$output" == *"wrong link target"*"wali/config.toml"* ]] || \
    fail "health did not explain the wrong wali config link"

  rm -f "${tmp}/config/wali/config.toml"
  ln -s "${repo_root}/wali/titan/config.toml" "${tmp}/config/wali/config.toml"
  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1) || \
    fail "health rejected the correct wali config link: $output"
}

test_dotfiles_health_accepts_prism_runtime() {
  local tmp
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  configure_prism_runtime "$tmp"

  PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd >/dev/null
}

test_setup_kitty_phase_links_nothing_into_the_tree() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  output=$(run_setup "$tmp" --dry-run --link-only --only kitty 2>&1) || \
    fail "kitty phase failed: ${output}"
  [[ "$output" != *"os-local.conf"* ]] || \
    fail "kitty phase still creates the OS selection link: ${output}"
  output=$(run_setup "$tmp" --dry-run --link-only --macos --only kitty 2>&1) || \
    fail "macOS kitty phase failed: ${output}"
  [[ "$output" != *"os-local.conf"* ]] || \
    fail "macOS kitty phase still creates the OS selection link: ${output}"
}

test_dotfiles_health_flags_files_the_tree_does_not_own() {
  local tmp fixture output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home/.dropbox" "${tmp}/config" "${tmp}/data" "${tmp}/state"
  prepare_health_fixture "$tmp"

  fixture="${tmp}/repo"
  mkdir -p "${fixture}/bin" "${fixture}/lib" "${fixture}/kitty"
  cp "${repo_root}/bin/dotfiles-health" "${fixture}/bin/"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "${fixture}/lib/"
  mkdir -p "$fixture/.git/objects" "$fixture/.git/refs"
  print -r -- 'ref: refs/heads/main' > "$fixture/.git/HEAD"
  assert_isolated_git_repo "$fixture" "Kitty leak-check fixture" run_fixture_command "$tmp"
  run_fixture_command "$tmp" git -C "$fixture" -c init.defaultBranch=main init -q
  print -r -- 'tracked' > "${fixture}/kitty/kitty.conf"
  run_fixture_command "$tmp" git -C "$fixture" add kitty/kitty.conf
  print -r -- 'left behind by an application' > "${fixture}/kitty/os-local.conf"
  print -r -- 'per-machine' > "${tmp}/state/noctalia.conf"
  ln -s "${tmp}/state/noctalia.conf" "${fixture}/kitty/noctalia.conf"
  rm -rf "${tmp}/config/kitty"
  ln -s "${fixture}/kitty" "${tmp}/config/kitty"
  local repo_root="$fixture"

  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  set -e

  [[ "$output" == *"not owned by the tree and syncing to every machine: kitty/os-local.conf"* ]] || \
    fail "health did not flag an unowned file under a config directory linked into the tree:
${output}"
  [[ "$output" != *"kitty/kitty.conf"* ]] || \
    fail "health flagged a tracked file"
  [[ "$output" != *"kitty/noctalia.conf"* ]] || \
    fail "health flagged a symlink routed out of the tree"
}

test_dotfiles_health_warns_while_a_dropbox_stall_is_on_record() {
  local tmp fixture state output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home/.dropbox" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  state="${tmp}/home/.local/state/dotfiles/dropbox-stall-watch.json"
  mkdir -p "${state:h}"

  output=$(run_health "$tmp" --skip-systemd 2>&1) || true
  [[ "$output" == *"[OK] Dropbox stalls: No check has run yet."* ]] || \
    fail "health did not accept a host without a check: ${output}"

  print -r -- '{"checked_at": 1000000, "complete": true, "client": ["Up to date"], "items":
    {"a/one": {"size": 1, "mtime_ns": 1, "waited": 7200, "stuck": true}},
    "stall": true, "notified_at": null}' > "$state"
  output=$(run_health "$tmp" --skip-systemd 2>&1) || true
  [[ "$output" == *"[WARN] Dropbox has not finished syncing 1 item for 2 hours"*"dropbox-stall-watch --report"* ]] || \
    fail "health did not warn about the stall: ${output}"

  print -r -- '{"checked_at": 1000000, "complete": true, "client": null, "items": {},
    "stall": false, "notified_at": null}' > "$state"
  output=$(run_health "$tmp" --skip-systemd 2>&1) || true
  [[ "$output" == *"[OK] Dropbox stalls: No stall on record"* ]] || \
    fail "health did not accept a finished stall: ${output}"

  fixture="${tmp}/repo"
  mkdir -p "${fixture}/bin" "${fixture}/lib"
  cp "${repo_root}/bin/dotfiles-health" "${fixture}/bin/"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "${fixture}/lib/"
  local repo_root="$fixture"
  output=$(run_health "$tmp" --skip-systemd 2>&1) || true
  [[ "$output" == *"[WARN] the Dropbox stall report could not be read"* ]] || \
    fail "health did not warn that the stall report cannot run: ${output}"
}

test_dotfiles_health_rejects_missing_or_external_prism_contexts() {
  local tmp fixture output exit_status context_state
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/bin" "$fixture/lib" "$fixture/prism/titan" "${tmp}/external"
  cp "${repo_root}/bin/dotfiles-health" "$fixture/bin/"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  ln -s "$fixture/prism/titan" "${tmp}/config/prism"
  local repo_root="$fixture"

  for context_state in missing external; do
    if [[ "$context_state" == external ]]; then
      ln -s "${tmp}/external" "$fixture/prism/titan/contexts"
    fi
    set +e
    output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "health accepted $context_state Prism contexts"
    [[ "$output" == *"[FAIL] not a real directory: ${tmp}/config/prism/contexts"* ]] || \
      fail "health did not identify $context_state Prism contexts"
  done
}

test_dotfiles_health_fails_when_prism_doctor_fails() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  prepare_health_fixture "$tmp"
  configure_prism_runtime "$tmp"

  set +e
  output=$(PRISM_TEST_HOSTNAME=titan PRISM_DOCTOR_STATUS=1 run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  [[ "$exit_status" -ne 0 ]] || fail "health should fail when prism doctor fails"
  [[ "$output" == *"generated file missing: prism.kdl"* ]] || \
    fail "expected prism doctor failure details"

  rm -rf "$tmp"
}

test_dotfiles_health_rejects_noctalia_config_warning() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"

  prepare_health_fixture "$tmp"
  print -r -- '[templates]' > "${tmp}/config/noctalia/obsolete.toml"
  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted a Noctalia config warning"
  [[ "$output" == *"Noctalia config warning or error"* ]] || \
    fail "health did not explain the validator warning: ${output}"
}

test_dotfiles_health_rejects_noctalia_template_state_override() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  mkdir -p "${tmp}/home/.local/state/noctalia"
  cat > "${tmp}/home/.local/state/noctalia/settings.toml" <<'EOF'
[theme.templates]
builtin_ids = ["btop", "kitty"]
community_ids = ["opencode", "zathura"]
EOF

  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted a state-overridden template selection"
  [[ "$output" == *"merged Noctalia template selection differs"* ]] || \
    fail "health did not explain the template state override: ${output}"
}

test_dotfiles_health_resolves_its_root_through_a_symlinked_path() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  # ~/d/dotfiles is a symlink spelling of the tree. Invoked through it, the
  # root must still be the physical path the link checks resolve to, or every
  # "inside the tree" comparison silently misses and the leak check skips.
  ln -s "$repo_root" "${tmp}/tree-alias"
  install_test_stubs "$tmp"

  output=$(run_fixture_command "$tmp" PATH="${tmp}/bin:$PATH" \
    "${tmp}/tree-alias/bin/dotfiles-health" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "health failed when invoked through a symlinked root: ${output}"
  [[ "$output" == *"Dotfiles root: ${repo_root}"* ]] || \
    fail "health did not resolve its root to the physical path: ${output}"
  [[ "$output" != *"skipping the leak check"* ]] || \
    fail "health skipped the leak check when invoked through a symlinked root: ${output}"
}

test_setup_dropbox_ignore_phase_marks_declared_paths() {
  local tmp fixture output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/lib" "$fixture/familiar" "${tmp}/home/.dropbox" "${tmp}/config"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  # a declared file that exists on this machine; crush/.crush is a declared
  # directory that does not exist yet
  printf 'DOTFILES_DROPBOX_IGNORED+=("app/state.yaml")\n' >> "$fixture/lib/dotfiles-setup-data.bash"
  mkdir -p "$fixture/app"
  printf 'state: []\n' > "$fixture/app/state.yaml"
  # the identity catalog is shared by every host, so it must keep syncing
  printf 'identities: []\n' > "$fixture/familiar/identities.yaml"

  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" \
    bash "$fixture/setup.sh" --headless --link-only --only dropbox-ignore 2>&1) || \
    fail "dropbox-ignore phase failed: ${output}"

  [[ -d "$fixture/crush/.crush" ]] || \
    fail "phase did not create the declared directory before marking it"
  [[ "$(attr -q -g com.dropbox.ignored "$fixture/crush/.crush")" == "1" ]] || \
    fail "phase did not mark the declared directory"
  [[ "$(attr -q -g com.dropbox.ignored "$fixture/app/state.yaml")" == "1" ]] || \
    fail "phase did not mark the declared file"
  [[ "$(attr -q -g com.dropbox.ignored "$fixture/familiar/identities.yaml" 2>/dev/null)" != "1" ]] || \
    fail "phase marked the shared identity catalog"
  [[ ! -e "$fixture/familiar/themes/../nonexistent" ]]
  [[ -d "$fixture/familiar/themes" ]] || \
    fail "phase did not create every declared directory"
  [[ ! -e "$fixture/fcitx" ]] || \
    fail "phase created retired fcitx directory"

  # idempotent: a second run marks nothing again
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" \
    bash "$fixture/setup.sh" --headless --link-only --only dropbox-ignore 2>&1) || \
    fail "second dropbox-ignore run failed: ${output}"
  [[ "$output" == *"[SKIPPING] already ignored: crush/.crush/"* ]] || \
    fail "second run did not report the directory as already ignored: ${output}"
  [[ "$output" != *"attr -s"* ]] || \
    fail "second run re-marked a path: ${output}"

  # a declared file that does not exist is left alone, not created
  rm "$fixture/app/state.yaml"
  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" \
    bash "$fixture/setup.sh" --headless --link-only --only dropbox-ignore 2>&1) || \
    fail "dropbox-ignore run with a missing file failed: ${output}"
  [[ ! -e "$fixture/app/state.yaml" ]] || \
    fail "phase created a declared file"
  [[ "$output" == *"[SKIPPING] not present yet: app/state.yaml"* ]] || \
    fail "phase did not say the file is not present yet: ${output}"
}

test_setup_dropbox_ignore_phase_dry_run_writes_nothing() {
  local tmp fixture output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/lib" "$fixture/familiar/themes" "${tmp}/home/.dropbox" "${tmp}/config"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"

  output=$(run_fixture_command "$tmp" XDG_STATE_HOME="${tmp}/state" \
    bash "$fixture/setup.sh" --headless --dry-run --link-only --only dropbox-ignore 2>&1) || \
    fail "dry-run dropbox-ignore phase failed: ${output}"
  [[ "$output" == *"[DRY-RUN] attr -s com.dropbox.ignored -V 1 ${fixture}/familiar/themes"* ]] || \
    fail "dry run did not describe the attr command: ${output}"
  [[ "$(attr -q -g com.dropbox.ignored "$fixture/familiar/themes" 2>/dev/null)" != "1" ]] || \
    fail "dry run marked a path"
  [[ ! -d "$fixture/crush/.crush" ]] || fail "dry run created a directory"
}

test_dotfiles_health_fails_unmarked_declared_dropbox_ignore() {
  local tmp fixture output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  # a tree with one declared path present and unmarked: what a fresh Dropbox
  # sync of the other machine's write looks like before setup.sh has run here
  mkdir -p "$fixture/bin" "$fixture/lib" "$fixture/familiar/themes" \
    "${tmp}/home/.dropbox" "${tmp}/config" "${tmp}/data"
  cp "${repo_root}/bin/dotfiles-health" "$fixture/bin/"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  seed_external_checkouts "$tmp"
  install_test_stubs "$tmp"

  set +e
  output=$(run_fixture_command "$tmp" PATH="${tmp}/bin:$PATH" \
    "$fixture/bin/dotfiles-health" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted an unmarked declared path"
  [[ "$output" == *"declared per-machine but syncing: familiar/themes/ (run setup.sh)"* ]] || \
    fail "health did not name the unmarked declared path: ${output}"

  attr -s com.dropbox.ignored -V 1 "$fixture/familiar/themes" >/dev/null
  set +e
  output=$(run_fixture_command "$tmp" PATH="${tmp}/bin:$PATH" \
    "$fixture/bin/dotfiles-health" --skip-systemd --skip-noctalia-ipc 2>&1)
  set -e
  [[ "$output" != *"declared per-machine but syncing"* ]] || \
    fail "health still flagged the marked path: ${output}"
  [[ "$output" == *"declared per-machine paths are marked com.dropbox.ignored"* ]] || \
    fail "health did not report the marked declarations: ${output}"
  [[ "$output" == *"declared per-machine directory is absent: crush/.crush/ (run setup.sh)"* ]] || \
    fail "health did not warn about the absent declared directory: ${output}"
}

test_setup_dropbox_ignore_phase_skips_without_dropbox() {
  local tmp fixture output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/lib" "$fixture/familiar/themes" "${tmp}/home/d" "${tmp}/config"
  cp "${repo_root}/setup.sh" "$fixture/setup.sh"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"

  output=$(run_fixture_command "$tmp" \
    bash "$fixture/setup.sh" --headless --link-only --only dropbox-ignore 2>&1) || \
    fail "dropbox-ignore phase failed without Dropbox: ${output}"
  [[ "$output" == *"[SKIPPING] Dropbox is not configured on this host"* ]] || \
    fail "phase did not say it skipped for a missing Dropbox client: ${output}"
  [[ "$(attr -q -g com.dropbox.ignored "$fixture/familiar/themes" 2>/dev/null)" != "1" ]] || \
    fail "phase marked a path without Dropbox"
  [[ ! -d "$fixture/crush/.crush" && ! -e "${tmp}/home/d/rules.dropboxignore" ]] || \
    fail "phase wrote Dropbox state without Dropbox"

  output=$(run_fixture_command "$tmp" \
    bash "$fixture/setup.sh" --headless --link-only --check 2>&1 || true)
  [[ "$output" == *"python3 with tomllib"* && "$output" != *"attr"* ]] || \
    fail "preflight checked attr without Dropbox: ${output}"
}

test_dotfiles_health_skips_dropbox_checks_without_dropbox() {
  local tmp fixture output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  fixture="${tmp}/repo"
  mkdir -p "$fixture/bin" "$fixture/lib" "$fixture/familiar/themes" \
    "${tmp}/home" "${tmp}/config" "${tmp}/data"
  cp "${repo_root}/bin/dotfiles-health" "$fixture/bin/"
  cp "${repo_root}/lib/dotfiles-setup-data.bash" "$fixture/lib/"
  seed_external_checkouts "$tmp"
  install_test_stubs "$tmp"

  set +e
  output=$(run_fixture_command "$tmp" PATH="${tmp}/bin:$PATH" \
    "$fixture/bin/dotfiles-health" --skip-systemd --skip-noctalia-ipc 2>&1)
  set -e
  [[ "$output" != *"declared per-machine but syncing"* ]] || \
    fail "health flagged an unmarked path without Dropbox: ${output}"
  [[ "$output" == *"Dropbox is not configured on this host"* ]] || \
    fail "health did not report skipping the Dropbox checks: ${output}"
}

test_dotfiles_health_rejects_competing_wallpaper_rotators() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  mkdir -p "${tmp}/home/.local/state/noctalia"
  # Noctalia persists its own settings over the tracked config; this is the
  # override that let native rotation run beside wali-rotate.timer on titan.
  cat > "${tmp}/home/.local/state/noctalia/settings.toml" <<'EOF'
[wallpaper.automation]
enabled = true
EOF

  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e

  (( exit_status != 0 )) || fail "health accepted Noctalia native rotation beside wali-rotate.timer"
  [[ "$output" == *"competing wallpaper rotators"* && "$output" == *"wallpaper.automation.enabled"* ]] || \
    fail "health did not explain the competing rotators: ${output}"

  cat > "${tmp}/home/.local/state/noctalia/settings.toml" <<'EOF'
[wallpaper.automation]
enabled = false
EOF
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "health rejected disabled Noctalia automation: ${output}"
  [[ "$output" == *"wali-rotate.timer owns wallpaper rotation"* ]] || \
    fail "health did not report the single rotator: ${output}"
}

test_dotfiles_health_fails_wrong_opencode_theme_link() {
  local tmp output exit_status theme_link mockbin
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mockbin="${tmp}/bin"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "$mockbin"
  prepare_health_fixture "$tmp"
  theme_link="${tmp}/config/opencode.local/themes/noctalia.json"
  rm "$theme_link"
  ln -s "${tmp}/wrong-theme.json" "$theme_link"
  printf '#!/usr/bin/env bash\nexit 99\n' > "${mockbin}/realpath"
  chmod +x "${mockbin}/realpath"
  set +e
  output=$(PATH="${mockbin}:$PATH" run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  [[ "$exit_status" -ne 0 ]] || fail "health accepted wrong OpenCode theme link"
  [[ "$output" == *"wrong link target"* ]] || \
    fail "health did not explain wrong OpenCode theme link"
  rm -rf "$tmp"
}

test_dotfiles_health_rejects_symlinked_opencode_local() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  mv "${tmp}/config/opencode.local" "${tmp}/opencode-local-target"
  ln -s "${tmp}/opencode-local-target" "${tmp}/config/opencode.local"
  set +e
  output=$(run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  [[ "$exit_status" -ne 0 ]] || fail "health accepted symlinked opencode.local"
  [[ "$output" == *"not a real directory"* ]] || \
    fail "health did not explain symlinked opencode.local"
}



test_git_packing_setup_is_scoped_idempotent_and_dry_run_safe() {
  local tmp generated
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  generated="${tmp}/home/.gitconfig-synced"
  run_setup "$tmp" --dry-run --link-only --headless --only app-config >/dev/null
  [[ ! -e "$generated" ]] || fail "packing dry-run wrote an include"
  run_setup "$tmp" --link-only --headless --only shell >/dev/null
  [[ ! -e "$generated" ]] || fail "unrelated phase wrote a packing include"
  run_setup "$tmp" --link-only --headless --only app-config >/dev/null
  [[ -f "$generated" ]] || fail "app-config did not create packing include"
  cp "$generated" "${tmp}/original"
  run_setup "$tmp" --link-only --headless --only app-config >/dev/null
  cmp "$generated" "${tmp}/original" || fail "packing setup is not idempotent"
  print -- 'user-owned config' > "$generated"
  if run_setup "$tmp" --link-only --headless --only app-config >/dev/null 2>&1; then
    fail "setup ignored packing helper failure"
  fi
  [[ "$(<"$generated")" == 'user-owned config' ]] || fail "setup replaced user config"
}

test_git_packing_health_reports_missing_and_stale_without_repair() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_health_fixture "$tmp"
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || fail "$output"
  [[ "$output" == *"[OK] Git packing policy"* ]] || fail "health omitted packing check"
  print -- '# stale bytes' >> "${tmp}/home/.gitconfig-synced"
  if output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1); then
    fail "health accepted stale packing include"
  fi
  [[ "$output" == *"[FAIL] Git packing policy"* ]] || fail "health omitted packing failure"
  [[ "$(tail -1 "${tmp}/home/.gitconfig-synced")" == '# stale bytes' ]] || fail "health repaired stale bytes"
  rm "${tmp}/home/.gitconfig-synced"
  if run_health "$tmp" --skip-systemd --skip-noctalia-ipc >/dev/null 2>&1; then
    fail "health accepted missing packing include"
  fi
  [[ ! -e "${tmp}/home/.gitconfig-synced" ]] || fail "health recreated missing include"
}

test_git_packing_health_warns_for_stale_maintenance_locks() {
  local tmp repo name stale_lock output warning unreadable
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_health_fixture "$tmp"
  for name in 'stale repo' fresh unlocked nested/old; do
    repo="${tmp}/home/d/$name"
    mkdir -p "$repo/.git/objects" "$repo/.git/refs"
    print -- 'ref: refs/heads/main' > "$repo/.git/HEAD"
    assert_isolated_git_repo "$repo" "fixture" run_fixture_command "$tmp"
  done

  repo="${tmp}/home/d/stale repo"
  print -- 'loose object' | run_fixture_command "$tmp" git -C "$repo" hash-object -w --stdin >/dev/null
  stale_lock="$repo/.git/objects/maintenance.lock"
  run_fixture_command "$tmp" python3 - "$stale_lock" \
    "${tmp}/home/d/nested/old/.git/objects/maintenance.lock" \
    "${tmp}/home/d/fresh/.git/objects/maintenance.lock" <<'PY'
import os
from pathlib import Path
import sys
import time

for name, minutes in zip(sys.argv[1:], (90, 90, 30), strict=True):
    Path(name).touch()
    timestamp = time.time() - minutes * 60
    os.utime(name, (timestamp, timestamp))
PY

  unreadable="${tmp}/home/d/00-unreadable"
  mkdir -m 000 "$unreadable"
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || fail "$output"
  if [[ ! -x "$unreadable" ]]; then
    [[ "$output" == *'[WARN] cannot inspect Git maintenance'*'00-unreadable'* ]] ||
      fail 'health omitted the unreadable child warning'
  fi
  warning=$(print -r -- "$output" | rg --no-config 'maintenance\.lock') || fail 'health omitted the stale lock'
  [[ "$warning" == *'[WARN]'*'stale repo/.git/objects/maintenance.lock'*'1.5 hours old'*'loose-object count: 1'*'Peer host state is unknown'* ]] ||
    fail "health omitted the lock path, age, count, or peer limitation: $warning"
  [[ "$warning" != *$'\n'* ]] || fail "health reported more than one maintenance lock: $warning"
  [[ -f "$stale_lock" ]] || fail 'health removed the stale lock'
  [[ "$(run_fixture_command "$tmp" git -C "$repo" count-objects -v)" == 'count: 1'$'\n'* ]] ||
    fail 'health changed the loose-object count'
}

test_setup_links_hostkit_policies_for_known_host() {
  local tmp policy
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  PRISM_TEST_HOSTNAME=titan run_setup "$tmp" --link-only --headless >/dev/null
  for policy in governor.toml budget.toml; do
    [[ -L "${tmp}/config/hostkit/${policy}" ]] || \
      fail "expected linked hostkit ${policy} for titan"
    [[ "$(readlink "${tmp}/config/hostkit/${policy}")" == \
        "${repo_root}/hosts/titan/${policy}" ]] || \
      fail "expected hostkit ${policy} to point into repository"
  done
}

# titan's own manifest links the upkeep report's units and the band command. The checkouts
# are where the tasks registry says, under ~/d or anywhere else.
test_setup_links_the_upkeep_report_on_titan_without_enabling_it() {
  local tmp layout root ops band output unit_path
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  for layout in ordinary relocated; do
    root="${tmp}/${layout}"
    mkdir -p "${root}/home" "${root}/config" "${root}/data" "${root}/bin"
    install_retention_systemctl "$root" disabled
    ops="${root}/home/d/ops" band="${root}/home/d/band"
    seed_external_checkouts "$root"
    if [[ "$layout" == relocated ]]; then
      mkdir -p "${root}/src"
      cp -R "$ops" "${root}/src/ops"
      mv "$band" "${root}/src/band"
      ops="${root}/src/ops" band="${root}/src/band"
      sed -i -e "s|^ops = .*|ops = \"${ops}\"|" -e "s|^band = .*|band = \"${band}\"|" \
        "${root}/config/tasks/projects.toml"
    fi

    output=$(SYSTEMCTL_LOG="${root}/systemctl.log" PRISM_TEST_HOSTNAME=titan \
      run_setup "$root" --link-only --headless --only systemd --enable-user-timers 2>&1) || \
      fail "${layout}: titan's systemd phase failed: ${output}"
    [[ "$(readlink "${root}/config/systemd/user/band-upkeep.service")" == \
        "${ops}/systemd/user/band-upkeep.service" ]] || fail "${layout}: wrong upkeep service link"
    [[ "$(readlink "${root}/config/systemd/user/band-upkeep.timer")" == \
        "${ops}/systemd/user/band-upkeep.timer" ]] || fail "${layout}: wrong upkeep timer link"
    [[ "$(readlink "${root}/home/.local/bin/band")" == "${band}/bin/band" ]] || \
      fail "${layout}: wrong band link"

    # The notice's own words, run with the PATH of the ops unit.
    mkdir -p "${root}/home/.cargo/bin"
    printf '#!/bin/sh\n' > "${root}/home/.cargo/bin/tasks"
    chmod +x "${root}/home/.cargo/bin/tasks"
    unit_path="${root}/home/.cargo/bin:${root}/home/.local/bin:${root}/home/bin:/usr/local/bin:/usr/bin:/bin"
    output=$(env -i HOME="${root}/home" PATH="$unit_path" sh -c 'band upkeep show --seen') || \
      fail "${layout}: the linked band did not start"
    [[ "$output" == "band:upkeep show --seen" ]] || fail "${layout}: wrong command behind band: ${output}"

    rg -q -- 'enable --now obs-index.timer' "${root}/systemctl.log" || \
      fail "${layout}: expected setup to enable the other user timers"
    ! rg -q -- 'band-upkeep' "${root}/systemctl.log" || fail "${layout}: setup touched the upkeep timer"
    output=$(PRISM_TEST_HOSTNAME=titan \
      run_setup "$root" --dry-run --link-only --headless --only systemd --enable-user-timers)
    [[ "$output" == *"enable --now obs-index.timer"* && "$output" != *"enable --now band-upkeep"* ]] || \
      fail "${layout}: dry-run plans the wrong timers: ${output}"
  done
}

# Run health and require one line about the kernel-gate config; the exit status must
# agree with whether that line is a failure.
expect_kernel_gate_line() {
  local tmp="$1" expected="$2" output exit_status=0
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || exit_status=$?
  [[ "$output" == *"$expected"* ]] || fail "health did not report '${expected}': ${output}"
  if [[ "$expected" == "[FAIL]"* ]]; then
    (( exit_status != 0 )) || fail "health passed despite '${expected}'"
  else
    (( exit_status == 0 )) || fail "health failed beside '${expected}': ${output}"
  fi
}

test_health_compares_kernel_gate_config_without_atoms() {
  local tmp conf
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  conf="${tmp}/kernel-gate.conf"

  expect_kernel_gate_line "$tmp" "[OK] kernel-gate is not installed on this host"
  touch "${tmp}/kernel-gate"
  expect_kernel_gate_line "$tmp" "[FAIL] kernel-gate config is missing or unreadable: ${conf}"
  cp "${repo_root}/pacman/kernel-gate.conf" "$conf"
  expect_kernel_gate_line "$tmp" "[OK] kernel-gate config matches its source: ${conf}"
  # Text only: the installed file is never sourced.
  print -r -- "touch ${tmp}/sourced" >> "$conf"
  expect_kernel_gate_line "$tmp" "[FAIL] kernel-gate config differs from its source outside ATOMS_REPO"
  [[ ! -e "${tmp}/sourced" ]] || fail "health sourced the installed kernel-gate config"
}

test_health_compares_kernel_gate_config_with_atoms() {
  local tmp conf atoms
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  conf="${tmp}/kernel-gate.conf"
  atoms="${tmp}/home/d/atoms"
  print -r -- "atoms = \"${atoms}\"" >> "${tmp}/config/tasks/projects.toml"

  cp "${repo_root}/pacman/kernel-gate.conf" "$conf"
  expect_kernel_gate_line "$tmp" "[FAIL] kernel-gate config could not be rendered: "
  mkdir -p "$atoms"
  expect_kernel_gate_line "$tmp" \
    "[FAIL] kernel-gate config differs from its source: ${conf} has 'ATOMS_REPO=', expected 'ATOMS_REPO=${atoms}'"
  sed -i "s|^ATOMS_REPO=.*|ATOMS_REPO=${atoms}|" "$conf"
  expect_kernel_gate_line "$tmp" "[OK] kernel-gate config matches its source: ${conf}"
  TASKS_STUB_MODE=resolve_notice expect_kernel_gate_line "$tmp" \
    "[OK] kernel-gate config matches its source: ${conf}"
  TASKS_STUB_ONLY="hostkit wali prism pressure fam" expect_kernel_gate_line "$tmp" \
    "[FAIL] kernel-gate config could not be rendered: "
}

# A records client's tasks calls atoms unregistered and still names its checkout.
test_health_renders_kernel_gate_config_for_a_routed_atoms() {
  local tmp conf atoms
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  conf="${tmp}/kernel-gate.conf"
  atoms="${tmp}/home/d/atoms"
  print -r -- "atoms = { routed = \"${atoms}\" }" >> "${tmp}/config/tasks/projects.toml"
  mkdir -p "$atoms"

  cp "${repo_root}/pacman/kernel-gate.conf" "$conf"
  expect_kernel_gate_line "$tmp" \
    "[FAIL] kernel-gate config differs from its source: ${conf} has 'ATOMS_REPO=', expected 'ATOMS_REPO=${atoms}'"
  sed -i "s|^ATOMS_REPO=.*|ATOMS_REPO=${atoms}|" "$conf"
  expect_kernel_gate_line "$tmp" "[OK] kernel-gate config matches its source: ${conf}"
}

test_health_checks_titans_own_manifest() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  configure_prism_runtime "$tmp"
  rm "${tmp}/config/systemd/user/"band-upkeep.{service,timer} "${tmp}/home/.local/bin/band"
  output=$(PRISM_TEST_HOSTNAME=titan run_setup "$tmp" --link-only --headless --only systemd 2>&1) || \
    fail "titan's systemd phase failed: ${output}"

  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1) || \
    fail "health rejected titan's own links: ${output}"
  [[ "$output" == *"[OK] manifest: hosts/titan/install.toml"* ]] || \
    fail "health did not check titan's own manifest: ${output}"

  rm "${tmp}/home/.local/bin/band"
  set +e
  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a missing band link"
  [[ "$output" == *"manifest hosts/titan/install.toml: create"$'\t'"~/.local/bin/band"* ]] || \
    fail "health did not name the missing band link: ${output}"
}

test_preflight_asks_for_band_only_where_a_host_links_it() {
  local tmp output shadow entry
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  output=$(BAND_SOURCE_PRESENT=false PRISM_TEST_HOSTNAME=titan \
    run_setup "$tmp" --link-only --headless --only preflight 2>&1) || fail "preflight failed: ${output}"
  [[ "$output" == *"MISSING  band checkout"* && "$output" == *"clone band into ${tmp}/home/d/band"* ]] || \
    fail "preflight did not ask titan for the band checkout: ${output}"
  output=$(BAND_SOURCE_PRESENT=false \
    run_setup "$tmp" --link-only --headless --only preflight 2>&1) || fail "preflight failed: ${output}"
  [[ "$output" != *"band checkout"* ]] || fail "preflight asked another host for the band checkout: ${output}"

  # A host with a manifest of its own that has nothing from band.
  shadow="${tmp}/repo"
  mkdir -p "${shadow}/hosts/own-links"
  for entry in "${repo_root}"/*(DN); do
    [[ "${entry:t}" == hosts || "${entry:t}" == .git ]] && continue
    ln -s "$entry" "${shadow}/${entry:t}"
  done
  print -- '[links]' > "${shadow}/hosts/own-links/install.toml"
  output=$(BAND_SOURCE_PRESENT=false PRISM_TEST_HOSTNAME=own-links SETUP_ROOT="$shadow" \
    run_setup "$tmp" --link-only --headless --only preflight 2>&1) || fail "preflight failed: ${output}"
  [[ "$output" != *"band checkout"* ]] || fail "preflight asked for a band checkout nothing links: ${output}"
}

test_another_linux_host_needs_no_band() {
  local tmp output link BAND_SOURCE_PRESENT=false
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  ! rg -q '^band' "${tmp}/config/tasks/projects.toml" || fail "the fixture registered band"
  for link in config/systemd/user/band-upkeep.{service,timer} home/.local/bin/band; do
    [[ ! -e "${tmp}/${link}" && ! -L "${tmp}/${link}" ]] || fail "setup made ${link} on another host"
  done
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || fail "health failed without band: ${output}"
  [[ "$output" != *band-upkeep* && "$output" != *bin/band* && "$output" != *hosts/*/install.toml* ]] || \
    fail "health reported the upkeep links on another host: ${output}"
}

# The lsd and yazi migration belongs to the root manifest, whichever file is named install.toml.
test_a_host_manifest_leaves_the_legacy_directory_links_alone() {
  local tmp output name
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/legacy/lsd" "${tmp}/legacy/yazi"
  print -r -- "kept" > "${tmp}/legacy/yazi/theme.toml"
  for name in lsd yazi; do
    ln -s "${tmp}/legacy/${name}" "${tmp}/config/${name}"
  done
  output=$(PRISM_TEST_HOSTNAME=titan run_setup "$tmp" --link-only --headless --only systemd 2>&1) || \
    fail "titan's systemd phase failed: ${output}"
  [[ -L "${tmp}/config/systemd/user/band-upkeep.timer" ]] || fail "the host manifest was not applied"
  for name in lsd yazi; do
    [[ "$(readlink "${tmp}/config/${name}")" == "${tmp}/legacy/${name}" ]] || \
      fail "the systemd phase migrated ~/.config/${name}"
  done
  [[ -f "${tmp}/legacy/yazi/theme.toml" ]] || fail "the systemd phase moved the legacy yazi theme"
}

# Each phase asks only for the checkouts it uses, so a project tasks cannot look up
# stops the phases that need it and no other.
test_setup_phases_look_up_only_their_own_checkouts() {
  local tmp output spec phase_name prefixes prefix rest
  # A host with a niri config, and a manifest of its own that links out of band.
  local PRISM_TEST_HOSTNAME=titan
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home/.dropbox" "${tmp}/config" "${tmp}/data"
  for spec in \
    "preflight=prism wali ops hostkit fam band" \
    "external-clones=prism" \
    "shell=hostkit wali" \
    "graphical-config=hostkit prism fam ohai" \
    "common-config=hostkit" \
    "hostkit-policy=" \
    "systemd=hostkit fam" \
    "kitty=" \
    "lookout=look" \
    "app-config=hostkit prism fam ohai" \
    "noctalia-plugins=wali prism pressure fam" \
    "mime=hostkit fam" \
    "dropbox-ignore=" \
    "tmux="
  do
    phase_name="${spec%%=*}" prefixes="${spec#*=}"
    output=$(TASKS_STUB_ONLY="$prefixes" \
      run_setup "$tmp" --dry-run --no-packages --only "$phase_name" 2>&1) || \
      fail "${phase_name} looked up more than '${prefixes}': ${output}"
    [[ "$output" == *"ok      ${phase_name}"* ]] || fail "${phase_name} did not run: ${output}"
    for prefix in ${=prefixes}; do
      rest="${(j: :)${(@)${=prefixes}:#$prefix}}"
      output=$(TASKS_STUB_ONLY="$rest" \
        run_setup "$tmp" --dry-run --no-packages --only "$phase_name" 2>&1) && \
        fail "${phase_name} passed without its ${prefix} lookup: ${output}"
      [[ "$output" == *"for prefix '${prefix}'"* && "$output" == *"FAILED  ${phase_name}"* ]] || \
        fail "${phase_name} did not name the ${prefix} lookup: ${output}"
    done
  done

  # Without a desktop or external clones there is less to look up.
  for spec in "graphical-config=" "noctalia-plugins=" "app-config=hostkit" "external-clones="; do
    phase_name="${spec%%=*}" prefixes="${spec#*=}"
    output=$(TASKS_STUB_ONLY="$prefixes" \
      run_setup "$tmp" --dry-run --link-only --headless --only "$phase_name" 2>&1) || \
      fail "headless ${phase_name} looked up more than '${prefixes}': ${output}"
  done
}

# Everything a setup run left in the test's home, config, cache and data trees,
# apart from what every run seeds: the sibling checkouts and the tasks registry.
setup_run_writes() {
  local tmp="$1"
  ( cd "$tmp" && find home config cache data -mindepth 1 \
      -not -path 'home/d' -not -path 'home/d/*' \
      -not -path 'config/tasks' -not -path 'config/tasks/*' | LC_ALL=C sort )
}

# A fresh host fetches from GitHub over SSH with nobody there to accept a host key.
test_setup_adds_github_host_keys_and_health_checks_them() {
  local tmp output known_hosts
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/cache" "${tmp}/data"
  known_hosts="${tmp}/home/.ssh/known_hosts"

  output=$(run_setup "$tmp" --dry-run --link-only --headless --only ssh-known-hosts 2>&1) || \
    fail "ssh-known-hosts dry run failed: ${output}"
  [[ "$output" == *"[DRY-RUN]"*"SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"* ]] || \
    fail "the dry run did not name the keys it would add: ${output}"
  [[ ! -e "${tmp}/home/.ssh" ]] || fail "the dry run created ~/.ssh"

  output=$(run_setup "$tmp" --link-only --headless --only ssh-known-hosts 2>&1) || \
    fail "ssh-known-hosts phase failed: ${output}"
  [[ "$(setup_run_writes "$tmp")" == $'home/.ssh\nhome/.ssh/known_hosts' ]] || \
    fail "ssh-known-hosts phase wrote more than known_hosts: $(setup_run_writes "$tmp")"
  [[ "$(rg -c '^github\.com ' "$known_hosts")" == 3 ]] || fail "known_hosts lacks GitHub's keys"

  prepare_health_fixture "$tmp"
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "health failed with GitHub's keys in place: ${output}"
  [[ "$output" == *"[OK] GitHub SSH host keys"* ]] || fail "health did not check GitHub's keys: ${output}"

  sed -i 1d "$known_hosts"
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) && \
    fail "health passed with a GitHub key missing: ${output}"
  [[ "$output" == *"[FAIL] GitHub SSH host keys: "*"missing"* ]] || \
    fail "health did not name the missing key: ${output}"

  # A key GitHub did not publish stops this phase and leaves the file as it was.
  print -r -- "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcH" > "$known_hosts"
  output=$(run_setup "$tmp" --link-only --headless --only ssh-known-hosts,tmux 2>&1) && \
    fail "setup accepted an unlisted github.com key: ${output}"
  [[ "$output" == *"FAILED  ssh-known-hosts"* && "$output" == *"ok      tmux"* && "$output" == *"line 1"* ]] || \
    fail "setup did not report the unlisted key: ${output}"
  [[ "$(wc -l < "$known_hosts")" == 1 ]] || fail "setup changed known_hosts beside an unlisted key"
}

# A host activation runs this phase alone to link a new policy, so the phase makes
# the policy links and nothing else: no manifest link, no fzf theme file, no
# OpenCode migration.
test_setup_hostkit_policy_phase_links_only_the_policies() {
  local tmp shadow entry output writes
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"

  # A host with both policies.
  mkdir -p "${tmp}/both/home" "${tmp}/both/config" "${tmp}/both/cache" "${tmp}/both/data"
  output=$(PRISM_TEST_HOSTNAME=titan run_setup "${tmp}/both" \
    --link-only --headless --only hostkit-policy 2>&1) || \
    fail "hostkit-policy phase failed on a host with both policies: ${output}"
  [[ "$output" == *"ok      hostkit-policy"* ]] || \
    fail "hostkit-policy phase did not report itself: ${output}"
  [[ "$(readlink "${tmp}/both/config/hostkit/governor.toml")" == \
      "${repo_root}/hosts/titan/governor.toml" ]] || \
    fail "hostkit-policy phase did not link titan's governor.toml"
  [[ "$(readlink "${tmp}/both/config/hostkit/budget.toml")" == \
      "${repo_root}/hosts/titan/budget.toml" ]] || \
    fail "hostkit-policy phase did not link titan's budget.toml"
  writes=$(setup_run_writes "${tmp}/both")
  [[ "$writes" == $'config/hostkit\nconfig/hostkit/budget.toml\nconfig/hostkit/governor.toml' ]] || \
    fail "hostkit-policy phase wrote more than the two policy links:
${writes}"

  # A host with only governor.toml, in a shadow of the tree: the repository's own
  # host directories each hold both files.
  shadow="${tmp}/repo"
  mkdir -p "${shadow}/hosts/governed-only"
  for entry in "${repo_root}"/*(DN); do
    [[ "${entry:t}" == hosts || "${entry:t}" == .git ]] && continue
    ln -s "$entry" "${shadow}/${entry:t}"
  done
  print -- 'governor = false' > "${shadow}/hosts/governed-only/governor.toml"
  mkdir -p "${tmp}/one/home" "${tmp}/one/config" "${tmp}/one/cache" "${tmp}/one/data"
  output=$(PRISM_TEST_HOSTNAME=governed-only SETUP_ROOT="$shadow" run_setup "${tmp}/one" \
    --link-only --headless --only hostkit-policy 2>&1) || \
    fail "hostkit-policy phase failed on a host with only governor.toml: ${output}"
  [[ "$(readlink "${tmp}/one/config/hostkit/governor.toml")" == \
      "${shadow}/hosts/governed-only/governor.toml" ]] || \
    fail "hostkit-policy phase did not link a lone governor.toml"
  writes=$(setup_run_writes "${tmp}/one")
  [[ "$writes" == $'config/hostkit\nconfig/hostkit/governor.toml' ]] || \
    fail "hostkit-policy phase wrote more than the governor.toml link:
${writes}"

  # A host with no policy: nothing at all.
  mkdir -p "${tmp}/none/home" "${tmp}/none/config" "${tmp}/none/cache" "${tmp}/none/data"
  output=$(run_setup "${tmp}/none" --link-only --headless --only hostkit-policy 2>&1) || \
    fail "hostkit-policy phase failed on a host with no policy: ${output}"
  writes=$(setup_run_writes "${tmp}/none")
  [[ -z "$writes" ]] || fail "hostkit-policy phase wrote on a host with no policy:
${writes}"
}

test_setup_common_config_phase_leaves_hostkit_policies_alone() {
  local tmp
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  PRISM_TEST_HOSTNAME=titan run_setup "$tmp" --link-only --headless --only common-config >/dev/null
  [[ ! -e "${tmp}/config/hostkit/budget.toml" && ! -L "${tmp}/config/hostkit/budget.toml" ]] || \
    fail "common-config still links the hostkit budget policy"
  [[ ! -e "${tmp}/config/hostkit/governor.toml" && ! -L "${tmp}/config/hostkit/governor.toml" ]] || \
    fail "common-config links the hostkit governor policy"
}

test_health_fails_when_hostkit_config_missing_or_scan_root_diverges() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_health_fixture "$tmp"

  rm -f "${tmp}/config/hostkit/config.toml"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted missing hostkit config"
  [[ "$output" == *"hostkit/config.toml"* ]] || \
    fail "health did not name missing hostkit config: ${output}"

  ln -s "${repo_root}/hostkit/config.toml" "${tmp}/config/hostkit/config.toml"

  set +e
  output=$(WORKTREE_SCAN_ROOT="${tmp}/other" run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted diverging WORKTREE_SCAN_ROOT"
  [[ "$output" == *"diverges"* || "$output" == *"WORKTREE_SCAN_ROOT"* ]] || \
    fail "health did not report diverging WORKTREE_SCAN_ROOT: ${output}"
}

test_health_fails_when_host_budget_missing_or_policy_invalid() {
  local tmp output exit_status old_schema_output old_schema_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  prepare_health_fixture "$tmp"

  mkdir -p "${tmp}/nobudget/bin"
  for cmd in "${tmp}"/bin/*; do
    [[ -e "$cmd" ]] || continue
    [[ "${cmd:t}" == "host-budget" ]] && continue
    ln -s "$cmd" "${tmp}/nobudget/bin/${cmd:t}"
  done
  rm -f "${tmp}/home/.local/bin/host-budget"

  set +e
  output=$(TEST_PATH="${tmp}/nobudget/bin:/usr/bin:/bin" run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted missing host-budget on PATH"
  [[ "$output" == *"host-budget is not on PATH"* ]] || \
    fail "health did not report host-budget missing on PATH: ${output}"

  # A governor.toml that is not TOML, then one in the old budget schema.
  register_tmp_cleanup "${repo_root}/hosts/_test_corrupt"
  mkdir -p "${repo_root}/hosts/_test_corrupt"
  printf 'invalid = toml [[[\n' > "${repo_root}/hosts/_test_corrupt/governor.toml"

  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  cp "${repo_root}/hosts/titan/budget.toml" "${repo_root}/hosts/_test_corrupt/governor.toml"
  old_schema_output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  old_schema_status=$?
  rm -rf "${repo_root}/hosts/_test_corrupt"
  set -e
  (( exit_status != 0 )) || fail "health accepted corrupt governor policy"
  [[ "$output" == *"host-budget policy invalid: ${repo_root}/hosts/_test_corrupt/governor.toml"* ]] || \
    fail "health did not report invalid host-budget policy: ${output}"
  [[ "$output" == *"[OK] host-budget policy: ${repo_root}/hosts/titan/governor.toml"* && \
     "$output" == *"[OK] host-budget policy: ${repo_root}/hosts/europa/governor.toml"* ]] || \
    fail "health did not validate each host's governor policy: ${output}"
  (( old_schema_status != 0 )) || fail "health accepted a budget policy as governor.toml"
  [[ "$old_schema_output" == *"host-budget policy invalid: ${repo_root}/hosts/_test_corrupt/governor.toml"* ]] || \
    fail "health did not report an old-schema governor policy: ${old_schema_output}"
}

test_health_checks_the_installed_governor_policy() {
  local tmp output exit_status link
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"
  configure_prism_runtime "$tmp"
  link="${tmp}/config/hostkit/governor.toml"

  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1) || \
    fail "health rejected titan's linked policies: ${output}"
  [[ "$output" == *"[OK] link: ${link} -> ${repo_root}/hosts/titan/governor.toml"* ]] || \
    fail "health did not check the governor policy link: ${output}"
  [[ "$output" == *"[OK] link: ${tmp}/config/hostkit/budget.toml -> ${repo_root}/hosts/titan/budget.toml"* ]] || \
    fail "health no longer checks the budget policy link: ${output}"
  [[ "$output" == *"[OK] host-budget show"* ]] || \
    fail "health did not read the installed policy with host-budget show: ${output}"

  rm "$link"
  set +e
  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a host whose governor policy is not linked"
  [[ "$output" == *"not a symlink: ${link}"* ]] || \
    fail "health did not name the missing governor policy link: ${output}"

  ln -s "${repo_root}/hosts/europa/governor.toml" "$link"
  set +e
  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted another host's governor policy"
  [[ "$output" == *"wrong link target: ${link}"* ]] || \
    fail "health did not explain the wrong governor policy link: ${output}"

  # An installed policy the command refuses is reported by `show`, beside its link.
  rm "$link"
  mkdir -p "${tmp}/policy"
  printf 'invalid = toml [[[\n' > "${tmp}/policy/governor.toml"
  ln -s "${tmp}/policy/governor.toml" "$link"
  set +e
  output=$(PRISM_TEST_HOSTNAME=titan run_health "$tmp" --skip-systemd 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted an installed governor policy that does not load"
  [[ "$output" == *"host-budget show failed"* ]] || \
    fail "health did not report the failing host-budget show: ${output}"
}

test_setup_converts_bin_directory_and_links_tracked_scripts() {
  local tmp output exit_status
  local -a reply
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  ln -s "${repo_root}/bin" "${tmp}/home/bin"

  run_setup "$tmp" --link-only --headless --only shell >/dev/null

  [[ -d "${tmp}/home/bin" && ! -L "${tmp}/home/bin" ]] || \
    fail "setup did not convert ~/bin from a directory symlink to a real directory"
  [[ -L "${tmp}/home/bin/dotfiles-health" && "$(readlink "${tmp}/home/bin/dotfiles-health")" == "${repo_root}/bin/dotfiles-health" ]] || \
    fail "setup did not link ~/bin/dotfiles-health to the tracked script"
  [[ -L "${tmp}/home/bin/prism" && "$(readlink "${tmp}/home/bin/prism")" == "${repo_root}/bin/prism" ]] || \
    fail "setup did not link ~/bin/prism to the tracked script"

  printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/home/bin/unmanaged-tool"
  chmod +x "${tmp}/home/bin/unmanaged-tool"
  run_setup "$tmp" --link-only --headless --only shell >/dev/null
  [[ -f "${tmp}/home/bin/unmanaged-tool" && ! -L "${tmp}/home/bin/unmanaged-tool" ]] || \
    fail "setup removed an unmanaged file in ~/bin"

  prepare_health_fixture "$tmp"
  output=$(run_fixture_command "$tmp" "${tmp}/home/bin/dotfiles-health" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "dotfiles-health failed when invoked via ~/bin/dotfiles-health symlink: ${output}"

  rm "${tmp}/home/bin/prism"
  printf '#!/usr/bin/env bash\nexit 0\n' > "${tmp}/home/bin/prism"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a regular file replacing ~/bin/prism"
  [[ "$output" == *"refuse"$'\t'"~/bin/prism"* ]] || \
    fail "health did not flag the regular file at ~/bin/prism: ${output}"

  ln -sf "${tmp}/missing-prism" "${tmp}/home/bin/prism"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted a broken link at ~/bin/prism"
  [[ "$output" == *"repoint"$'\t'"~/bin/prism"* ]] || \
    fail "health did not flag the wrong link at ~/bin/prism: ${output}"
}

test_setup_and_health_enforce_manifests_and_retired_configs() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  prepare_health_fixture "$tmp"

  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "healthy fixture failed manifest checks: ${output}"
  [[ "$output" == *"[OK] manifest: install.toml"* ]] || \
    fail "health did not report install.toml ok: ${output}"
  [[ "$output" == *"[OK] manifest: install-linux.toml"* ]] || \
    fail "health did not report install-linux.toml ok: ${output}"
  [[ "$output" == *"[OK] manifest: install-graphical.toml"* ]] || \
    fail "health did not report install-graphical.toml ok: ${output}"

  ln -s "${repo_root}/snakemake" "${tmp}/config/snakemake"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted retired snakemake symlink"
  [[ "$output" == *"remove"$'\t'"${tmp}/config/snakemake"* ]] || \
    fail "health did not report retired snakemake symlink: ${output}"

  run_setup "$tmp" --link-only --headless --only common-config >/dev/null
  [[ ! -e "${tmp}/config/snakemake" && ! -L "${tmp}/config/snakemake" ]] || \
    fail "setup did not remove retired snakemake symlink"

  [[ ! -e "${tmp}/config/fcitx" && ! -L "${tmp}/config/fcitx" ]] || \
    fail "fresh fixture should not link retired fcitx config"
  ln -s "${repo_root}/fcitx" "${tmp}/config/fcitx"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted retired fcitx symlink"
  [[ "$output" == *"remove"$'\t'"${tmp}/config/fcitx"* ]] || \
    fail "health did not report retired fcitx symlink: ${output}"

  run_setup "$tmp" --link-only --headless --only mime >/dev/null
  [[ ! -e "${tmp}/config/fcitx" && ! -L "${tmp}/config/fcitx" ]] || \
    fail "setup did not remove retired fcitx symlink"

  ln -s "${tmp}/foreign-fcitx" "${tmp}/config/fcitx"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted foreign link at retired fcitx path"
  [[ "$output" == *"refuse"$'\t'"${tmp}/config/fcitx"* ]] || \
    fail "health did not refuse foreign link at retired fcitx path: ${output}"
  rm -f "${tmp}/config/fcitx"

  rm -rf "${tmp}/config/lsd"
  ln -s "${repo_root}/lsd" "${tmp}/config/lsd"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted legacy lsd directory symlink"
  [[ "$output" == *"convert"$'\t'"${tmp}/config/lsd"* ]] || \
    fail "health did not report legacy lsd directory symlink: ${output}"
  run_setup "$tmp" --link-only --headless --only common-config >/dev/null

  rm -rf "${tmp}/config/yazi"
  ln -s "${repo_root}/yazi" "${tmp}/config/yazi"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted legacy yazi directory symlink"
  [[ "$output" == *"convert"$'\t'"${tmp}/config/yazi"* ]] || \
    fail "health did not report legacy yazi directory symlink: ${output}"
  run_setup "$tmp" --link-only --headless --only common-config >/dev/null

  rm -rf "${tmp}/config/kitty"
  ln -s "${tmp}/missing-kitty" "${tmp}/config/kitty"
  set +e
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "health accepted broken kitty symlink"
  [[ "$output" == *"repoint"$'\t'"${tmp}/config/kitty"* ]] || \
    fail "health did not report broken kitty symlink: ${output}"
}

test_setup_migrates_legacy_yazi_symlink_across_full_phase_order() {
  local tmp
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data" "${tmp}/legacy-yazi/flavors/noctalia.yazi"
  printf 'theme = "dark"\n' > "${tmp}/legacy-yazi/theme.toml"
  printf 'flavor = "noctalia"\n' > "${tmp}/legacy-yazi/flavors/noctalia.yazi/flavor.toml"
  ln -s "${tmp}/legacy-yazi" "${tmp}/config/yazi"
  ln -s "${repo_root}/lsd" "${tmp}/config/lsd"

  run_setup "$tmp" --link-only --headless >/dev/null

  [[ -d "${tmp}/config/yazi" && ! -L "${tmp}/config/yazi" ]] || \
    fail "full setup did not convert legacy yazi directory symlink into a real directory"
  [[ "${tmp}/config/yazi/yazi.toml" -ef "${repo_root}/yazi/yazi.toml" ]] || \
    fail "full setup did not link tracked yazi.toml"
  [[ -f "${tmp}/config/yazi/theme.toml" && "$(<"${tmp}/config/yazi/theme.toml")" == 'theme = "dark"' ]] || \
    fail "full setup did not preserve legacy yazi theme.toml"
  [[ -f "${tmp}/config/yazi/flavors/noctalia.yazi/flavor.toml" && "$(<"${tmp}/config/yazi/flavors/noctalia.yazi/flavor.toml")" == 'flavor = "noctalia"' ]] || \
    fail "full setup did not preserve legacy yazi flavors directory"
  [[ -d "${tmp}/config/lsd" && ! -L "${tmp}/config/lsd" ]] || \
    fail "full setup did not convert legacy lsd directory symlink into a real directory"
  [[ "${tmp}/config/lsd/config.yaml" -ef "${repo_root}/lsd/config.yaml" ]] || \
    fail "full setup did not link tracked lsd/config.yaml"
}

test_setup_backs_up_existing_regular_configs_and_refuses_existing_bak() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  printf '# custom bashrc\n' > "${tmp}/home/.bashrc"

  output=$(run_setup "$tmp" --link-only --headless --only shell 2>&1) || \
    fail "setup failed to back up preexisting ~/.bashrc: ${output}"
  [[ -f "${tmp}/home/.bashrc.bak" && "$(<"${tmp}/home/.bashrc.bak")" == '# custom bashrc' ]] || \
    fail "setup did not back up preexisting ~/.bashrc to ~/.bashrc.bak"
  [[ -L "${tmp}/home/.bashrc" && "$(readlink "${tmp}/home/.bashrc")" == "${repo_root}/bashrc" ]] || \
    fail "setup did not replace backed-up ~/.bashrc with the tracked symlink"

  rm "${tmp}/home/.bashrc"
  printf '# second bashrc\n' > "${tmp}/home/.bashrc"
  set +e
  output=$(run_setup "$tmp" --link-only --headless --only shell 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "setup overwrote an existing .bak file"
  [[ "$output" == *"Refusing to overwrite existing backup: ${tmp}/home/.bashrc.bak"* ]] || \
    fail "setup did not report the existing backup refusal: ${output}"
  [[ "$(<"${tmp}/home/.bashrc.bak")" == '# custom bashrc' ]] || \
    fail "setup modified the existing .bak file"
}

test_setup_and_launchers_resolve_registered_checkouts_outside_home_d() {
  local tmp relocated_tmp ext_xdg fixture output exit_status entry tree_path
  local -a theme_paths theme_before
  tmp=$(make_tmpdir)
  relocated_tmp=$(make_tmpdir)
  ext_xdg=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  register_tmp_cleanup "$relocated_tmp"
  register_tmp_cleanup "$ext_xdg"

  mkdir -p "${tmp}/home/.dropbox" "${tmp}/data" "${tmp}/bin"
  install_test_stubs "$tmp"
  # The graphical phase needs a host with a niri config; the same one on every machine.
  printf '#!/bin/sh\necho titan\n' > "${tmp}/bin/hostname"
  chmod +x "${tmp}/bin/hostname"

  # Seed relocated checkouts outside $HOME/d (in $relocated_tmp) and tasks registry in $ext_xdg
  mkdir -p "${relocated_tmp}/prism/bin" "${relocated_tmp}/prism/integrations/noctalia-plugin" \
    "${relocated_tmp}/wali/bin" "${relocated_tmp}/wali/integrations/noctalia-plugin" "${relocated_tmp}/wali/systemd" \
    "${relocated_tmp}/ops/systemd/user" \
    "${relocated_tmp}/noctalia-resource-alert" \
    "${relocated_tmp}/lookout/bin" \
    "${relocated_tmp}/hostkit/bin" "${relocated_tmp}/hostkit/systemd/user" \
    "${ext_xdg}/tasks"

  cat > "${relocated_tmp}/prism/bin/prism" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "check" && "${2:-}" == "--json" ]]; then
  printf '{"checks": []}\n'
  exit 0
fi
printf 'relocated-prism:%s\n' "$*"
EOF
  cat > "${relocated_tmp}/wali/bin/walictl" <<'EOF'
#!/usr/bin/env bash
printf 'relocated-walictl:%s\n' "$*"
EOF
  chmod +x "${relocated_tmp}/prism/bin/prism" "${relocated_tmp}/wali/bin/walictl"
  touch "${relocated_tmp}/prism/integrations/noctalia-plugin/plugin.toml" \
    "${relocated_tmp}/wali/integrations/noctalia-plugin/plugin.toml" \
    "${relocated_tmp}/wali/systemd/wali-rotate.service" \
    "${relocated_tmp}/wali/systemd/wali-rotate.timer" \
    "${relocated_tmp}/wali/systemd/wali-phone-sync.service" \
    "${relocated_tmp}/wali/systemd/wali-phone-sync.timer" \
    "${relocated_tmp}/ops/systemd/user/obs-index.service" \
    "${relocated_tmp}/ops/systemd/user/obs-index.timer" \
    "${relocated_tmp}/hostkit/systemd/user/git-index-retention.service" \
    "${relocated_tmp}/hostkit/systemd/user/git-index-retention.timer" \
    "${relocated_tmp}/hostkit/systemd/user/git-index-health.service" \
    "${relocated_tmp}/hostkit/systemd/user/git-index-health.timer" \
    "${relocated_tmp}/noctalia-resource-alert/plugin.toml"
  printf '#!/bin/sh\nexit 0\n' > "${relocated_tmp}/lookout/bin/lookout"
  chmod +x "${relocated_tmp}/lookout/bin/lookout"

  mkdir -p "${relocated_tmp}/prism/integrations/niri" "${relocated_tmp}/wali/shell" \
    "${relocated_tmp}/familiar/bin" "${relocated_tmp}/familiar/integrations/noctalia-plugin" \
    "${relocated_tmp}/ohai/src"
  touch "${relocated_tmp}/familiar/integrations/noctalia-plugin/plugin.toml"
  touch "${relocated_tmp}/ohai/src/shell.qml"
  printf 'prism palette template\n' > "${relocated_tmp}/prism/integrations/niri/noctalia-palette.template"
  printf 'export WALI_FIXTURE=relocated\n' > "${relocated_tmp}/wali/shell/wali.zsh"

  mkdir -p "${relocated_tmp}/cats checkout/.venv/bin"
  cat > "${relocated_tmp}/cats checkout/.venv/bin/cats" <<'EOF'
#!/usr/bin/env sh
printf 'relocated-cats:%s\n' "$1"
EOF
  chmod +x "${relocated_tmp}/cats checkout/.venv/bin/cats"

  # Copy the hostkit and ops launchers, then leave ~/d empty for git-packing-policy.
  seed_external_checkouts "$tmp"
  cp -a "${tmp}/home/d/hostkit/." "${relocated_tmp}/hostkit/"
  cp -a "${tmp}/home/d/ops/." "${relocated_tmp}/ops/"
  cp -a "${tmp}/home/d/band" "${relocated_tmp}/band"
  rm -rf "${tmp}/home/d" "${tmp}/config"
  mkdir -p "${tmp}/home/d"

  cat > "${ext_xdg}/tasks/projects.toml" <<EOF
[projects]
hostkit = "${relocated_tmp}/hostkit"
wali = "${relocated_tmp}/wali"
prism = "${relocated_tmp}/prism"
pressure = "${relocated_tmp}/noctalia-resource-alert"
fam = "${relocated_tmp}/familiar"
ohai = "${relocated_tmp}/ohai"
ops = "${relocated_tmp}/ops"
look = "${relocated_tmp}/lookout"
band = "${relocated_tmp}/band"
EOF

  # 1. Verify bin/prism and bin/walictl honor external XDG_CONFIG_HOME outside $HOME
  output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
    WORKTREE_SCAN_ROOT="${tmp}/missing-scan-root" PATH="${tmp}/bin:/usr/bin:/bin" \
    "${repo_root}/bin/prism" doctor 2>&1) || \
    fail "bin/prism failed with relocated checkout: ${output}"
  [[ "$output" == "relocated-prism:doctor" ]] || \
    fail "bin/prism did not execute relocated prism: ${output}"

  output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
    WORKTREE_SCAN_ROOT="${tmp}/missing-scan-root" PATH="${tmp}/bin:/usr/bin:/bin" \
    "${repo_root}/bin/walictl" status 2>&1) || \
    fail "bin/walictl failed with relocated checkout: ${output}"
  [[ "$output" == "relocated-walictl:status" ]] || \
    fail "bin/walictl did not execute relocated walictl: ${output}"

  # 2. Verify setup.sh phases (preflight, graphical-config, systemd, noctalia-plugins) and bin/dotfiles-health resolve relocated checkouts via XDG_CONFIG_HOME
  theme_paths=(kitty/prism-generated.conf niri/prism.kdl)
  for entry in "${DOTFILES_NOCTALIA_GENERATED[@]}"; do
    theme_paths+=("${entry%%:*}")
  done
  for tree_path in "${theme_paths[@]}"; do
    theme_before+=("$(stat -c '%d:%i %y %z %N' -- "${repo_root}/$tree_path" 2>/dev/null || print -r -- absent)")
  done
  fixture="${tmp}/repo"
  mkdir -p "$fixture"
  # Stage tracked working files without copying Git metadata or live state.
  env -i HOME="${tmp}/home" PATH=/usr/bin:/bin \
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
    git -C "$repo_root" ls-files -z | tar -C "$repo_root" --null -T - -cf - | \
    tar -C "$fixture" -xf -

  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test LOGNAME=dotfiles-test \
    XDG_CONFIG_HOME="$ext_xdg" XDG_CACHE_HOME="${tmp}/cache" \
    XDG_DATA_HOME="${tmp}/data" XDG_STATE_HOME="${tmp}/home/.local/state" \
    WORKTREE_SCAN_ROOT="${tmp}/missing-scan-root" \
    GIT_CONFIG_GLOBAL="${tmp}/home/.gitconfig" GIT_CONFIG_NOSYSTEM=1 \
    PATH="${tmp}/bin:/usr/bin:/bin" \
    CATS_ROOT="${relocated_tmp}/cats checkout" \
    bash "$fixture/setup.sh" --link-only \
    --only preflight,ssh-known-hosts,shell,common-config,hostkit-policy,app-config,graphical-config,systemd,noctalia-plugins,dropbox-ignore 2>&1) || \
    fail "setup.sh failed with relocated checkouts: ${output}"

  [[ "$output" == *"relocated-prism:apply niri"* ]] || \
    fail "graphical-config phase did not execute relocated prism: ${output}"
  [[ "${tmp}/home/.local/bin/gh" -ef "${relocated_tmp}/ops/bin/gh" ]] || \
    fail "shell phase did not link gh from relocated ops checkout"
  [[ "$(readlink "${ext_xdg}/systemd/user/wali-rotate.service")" == "${relocated_tmp}/wali/systemd/wali-rotate.service" ]] || \
    fail "systemd phase did not link wali-rotate.service from relocated wali checkout"
  [[ "$(readlink "${ext_xdg}/systemd/user/git-index-retention.service")" == "${relocated_tmp}/hostkit/systemd/user/git-index-retention.service" ]] || \
    fail "systemd phase did not link git-index-retention.service from relocated hostkit checkout"
  [[ "$(readlink "${tmp}/data/noctalia/plugins/prism")" == "${relocated_tmp}/prism/integrations/noctalia-plugin" ]] || \
    fail "noctalia-plugins phase did not link prism from relocated prism checkout"
  [[ "$(readlink "${tmp}/data/noctalia/plugins/resource-pressure-alert")" == "${relocated_tmp}/noctalia-resource-alert" ]] || \
    fail "noctalia-plugins phase did not link resource-pressure-alert from relocated checkout"
  [[ "$(readlink "${tmp}/data/noctalia/plugins/familiar")" == "${relocated_tmp}/familiar/integrations/noctalia-plugin" ]] || \
    fail "noctalia-plugins phase did not link familiar from relocated familiar checkout"

  python3 - "$ext_xdg" <<'PYTHON'
from pathlib import Path
import sys
import tomllib

config = Path(sys.argv[1])
with (config / "noctalia/templates.toml").open("rb") as stream:
    templates = tomllib.load(stream)["theme"]["templates"]["user"]
assert "ohai" not in templates, "retired ohai user template should not be present"
assert "ohai_toasts" not in templates, "retired ohai_toasts user template should not be present"
for name, expected in (
    ("prism", "prism palette template"),
):
    source = Path(templates[name]["input_path"].replace("$XDG_CONFIG_HOME", str(config)))
    assert source.read_text().strip() == expected, f"Noctalia did not find the relocated {name} template"
PYTHON
  [[ "${ext_xdg}/dotfiles/familiar" -ef "${relocated_tmp}/familiar" ]] || \
    fail "Familiar launchers did not follow the registry"
  [[ "${ext_xdg}/dotfiles/ohai" -ef "${relocated_tmp}/ohai" ]] || \
    fail "Ohai renderer link did not follow the registry"
  [[ "${ext_xdg}/dotfiles/wali.zsh" -ef "${relocated_tmp}/wali/shell/wali.zsh" ]] || \
    fail "Wali shell helpers did not follow the registry"
  output=$(env -i HOME="${tmp}/home" PATH="${tmp}/home/.local/bin:/usr/bin:/bin" \
    cats --version) || fail "shell phase did not install Cats on PATH"
  [[ "$output" == "relocated-cats:--version" ]] || fail "Cats did not execute from the selected checkout"

  # A searchable directory passes a bare -x test; setup must refuse it and keep the launcher.
  mkdir -p "${relocated_tmp}/broken cats/.venv/bin/cats"
  set +e
  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test LOGNAME=dotfiles-test \
    XDG_CONFIG_HOME="$ext_xdg" XDG_CACHE_HOME="${tmp}/cache" \
    XDG_DATA_HOME="${tmp}/data" XDG_STATE_HOME="${tmp}/home/.local/state" \
    WORKTREE_SCAN_ROOT="${tmp}/missing-scan-root" \
    GIT_CONFIG_GLOBAL="${tmp}/home/.gitconfig" GIT_CONFIG_NOSYSTEM=1 \
    PATH="${tmp}/bin:/usr/bin:/bin" \
    CATS_ROOT="${relocated_tmp}/broken cats" \
    bash "$fixture/setup.sh" --link-only --only shell 2>&1)
  exit_status=$?
  set -e
  (( exit_status != 0 )) || fail "setup accepted a directory as the Cats launcher: ${output}"
  [[ "$output" == *"CATS_ROOT must be an absolute Cats checkout"* ]] || \
    fail "setup did not name CATS_ROOT when refusing a directory: ${output}"
  [[ "${tmp}/home/.local/bin/cats" -ef "${relocated_tmp}/cats checkout/.venv/bin/cats" ]] || \
    fail "a refused CATS_ROOT replaced the existing Cats launcher"

  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test LOGNAME=dotfiles-test \
    XDG_CONFIG_HOME="$ext_xdg" XDG_CACHE_HOME="${tmp}/cache" \
    XDG_DATA_HOME="${tmp}/data" XDG_STATE_HOME="${tmp}/home/.local/state" \
    GIT_CONFIG_GLOBAL="${tmp}/home/.gitconfig" GIT_CONFIG_NOSYSTEM=1 \
    KERNEL_GATE_CONF="${tmp}/kernel-gate.conf" KERNEL_GATE_HELPER="${tmp}/kernel-gate" \
    PATH="${tmp}/bin:${tmp}/home/bin:${tmp}/home/.local/bin:/usr/bin:/bin" \
    "$fixture/bin/dotfiles-health" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "dotfiles-health failed with relocated checkouts: ${output}"

  local i
  for (( i = 1; i <= ${#theme_paths}; i++ )); do
    tree_path="${theme_paths[$i]}"
    [[ "$(stat -c '%d:%i %y %z %N' -- "${repo_root}/$tree_path" 2>/dev/null || print -r -- absent)" == "${theme_before[$i]}" ]] || \
      fail "relocated checkout test changed ${tree_path} in the source checkout"
  done

  # 3. Verify fallback when a prefix is omitted from projects.toml or tasks is absent
  output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
    WORKTREE_SCAN_ROOT="${tmp}/scan-fallback" PATH="${tmp}/bin:/usr/bin:/bin" \
    bash -c 'source "$1"; dotfiles_project_root unregistered' bash "${repo_root}/lib/dotfiles-setup-data.bash") || \
    fail "dotfiles_project_root failed to fall back for an unregistered prefix"
  [[ "$output" == "${tmp}/scan-fallback/unregistered" ]] || \
    fail "expected fallback path ${tmp}/scan-fallback/unregistered, got: ${output}"

  output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
    WORKTREE_SCAN_ROOT="${tmp}/scan-fallback" PATH="/usr/bin:/bin" \
    bash -c 'source "$1"; dotfiles_project_root prism' bash "${repo_root}/lib/dotfiles-setup-data.bash") || \
    fail "dotfiles_project_root failed to fall back when tasks is absent from PATH"
  [[ "$output" == "${tmp}/scan-fallback/prism" ]] || \
    fail "expected fallback path ${tmp}/scan-fallback/prism when tasks is absent, got: ${output}"

  # 4. Verify failure without silent fallback when the lookup fails or emits invalid/non-object JSON
  local mode
  for mode in nonzero bad_json bare_list; do
    set +e
    output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
      WORKTREE_SCAN_ROOT="${tmp}/scan-fallback" TASKS_STUB_MODE="$mode" \
      PATH="${tmp}/bin:/usr/bin:/bin" \
      bash -c 'source "$1"; dotfiles_project_root prism' bash "${repo_root}/lib/dotfiles-setup-data.bash" 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "dotfiles_project_root silently fell back on TASKS_STUB_MODE=${mode}: ${output}"

    set +e
    output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
      WORKTREE_SCAN_ROOT="${tmp}/scan-fallback" TASKS_STUB_MODE="$mode" \
      PATH="${tmp}/bin:/usr/bin:/bin" \
      "${repo_root}/bin/prism" doctor 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "bin/prism silently fell back on TASKS_STUB_MODE=${mode}: ${output}"

    set +e
    output=$(env -i HOME="${tmp}/home" XDG_CONFIG_HOME="$ext_xdg" \
      WORKTREE_SCAN_ROOT="${tmp}/scan-fallback" TASKS_STUB_MODE="$mode" \
      PATH="${tmp}/bin:/usr/bin:/bin" \
      "${repo_root}/bin/walictl" status 2>&1)
    exit_status=$?
    set -e
    (( exit_status != 0 )) || fail "bin/walictl silently fell back on TASKS_STUB_MODE=${mode}: ${output}"
  done
}


test_registry_lookups_ignore_the_current_checkout() {
  # On a records client, tasks refuses inside a project checkout whose records live on
  # another host. The registry is host-wide, so the lookups must not depend on the cwd.
  local tmp output checkout launcher
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  checkout="${tmp}/checkout"
  # HOME deliberately does not exist: a first setup can ask before it is populated.
  mkdir -p "${tmp}/bin" "$checkout" "${tmp}/prism/bin" "${tmp}/wali/bin"
  cat > "${tmp}/bin/tasks" <<EOF
#!/bin/sh
case "\$PWD" in
  "${checkout}"*) echo '{"error":{"kind":"records_on_titan"}}' >&2; exit 1 ;;
esac
[ "\$1 \$3" = "resolve --json" ] || exit 9
printf '{"results":[{"input":"%s","kind":"prefix","status":"resolved","checkout":"${tmp}/%s"}]}\\n' "\$2" "\$2"
EOF
  for launcher in prism/bin/prism wali/bin/walictl; do
    printf '#!/bin/sh\nprintf "%%s in %%s\\n" "$1" "$PWD"\n' > "${tmp}/${launcher}"
    chmod +x "${tmp}/${launcher}"
  done
  chmod +x "${tmp}/bin/tasks"

  # The launched command still runs where the caller stood.
  for launcher in prism walictl; do
    output=$(cd "$checkout" && env -i HOME="${tmp}/home" PATH="${tmp}/bin:/usr/bin:/bin" \
      "${repo_root}/bin/${launcher}" probe 2>&1) || \
      fail "bin/${launcher} failed inside a project checkout: ${output}"
    [[ "$output" == "probe in ${checkout}" ]] || \
      fail "bin/${launcher} did not keep the caller's directory: ${output}"
  done
  output=$(cd "$checkout" && env -i HOME="${tmp}/home" PATH="${tmp}/bin:/usr/bin:/bin" \
    bash -c 'source "$1"; dotfiles_project_root prism; pwd' bash \
    "${repo_root}/lib/dotfiles-setup-data.bash" 2>&1) || \
    fail "dotfiles_project_root failed inside a project checkout: ${output}"
  [[ "$output" == "${tmp}/prism"$'\n'"${checkout}" ]] || \
    fail "dotfiles_project_root gave the wrong root or moved the caller: ${output}"
}

prepare_mindful_owner_fixture() {
  local tmp="$1" command
  prepare_health_fixture "$tmp"
  [[ -d "${tmp}/home/bin" && ! -L "${tmp}/home/bin" ]] || fail "fixture bin must be a private real directory"
  for command in mindful mindful-tui mindful-release mindful-backup.mjs; do
    rm -f "${tmp}/home/bin/$command"
  done
  mkdir -p "${tmp}/config/systemd/user/timers.target.wants"
  ln -s "${tmp}/home/d/wali/systemd/wali-rotate.timer" "${tmp}/config/systemd/user/timers.target.wants/wali-rotate.timer"
  ln -s "${tmp}/home/d/hostkit/systemd/user/work-link.timer" "${tmp}/config/systemd/user/timers.target.wants/work-link.timer"
  cat > "${tmp}/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
[[ "${1:-}" == --user ]] || exit 64
shift
if [[ -n "${SYSTEMCTL_LOG:-}" ]]; then printf '%s\n' "$*" >> "$SYSTEMCTL_LOG"; fi
case "${1:-}" in
  is-enabled)
    [[ "$*" != *git-index-* && "$*" != *mindful-docker* ]] || exit 1
    printf 'enabled\n' ;;
  is-active) exit 1 ;;
  list-timers) exit 0 ;;
  *) printf 'unexpected fake systemctl query: %s\n' "$*" >&2; exit 64 ;;
esac
EOF
  chmod +x "${tmp}/bin/systemctl"
  mkdir -p "${tmp}/owner/bin"
  cat > "${tmp}/owner/bin/mindful" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$MINDFUL_OWNER_LOG"
[[ "$*" == "runtime check --json" ]] || exit 64
if [[ "${MINDFUL_OWNER_STATUS:-0}" == 0 ]]; then
  printf '{"ok":true,"status":"inactive","problems":[]}\n'
else
  printf '{"ok":false,"status":"failed","problems":["fixture mismatch"]}\n'
fi
exit "${MINDFUL_OWNER_STATUS:-0}"
EOF
  chmod +x "${tmp}/owner/bin/mindful"
  ln -s "${tmp}/owner/bin/mindful" "${tmp}/home/bin/mindful"
}

test_mindful_owner_delegates_to_exact_home_launcher() {
  local tmp output
  tmp=$(make_tmpdir); register_tmp_cleanup "$tmp"
  prepare_mindful_owner_fixture "$tmp"
  printf '#!/bin/sh\nexit 99\n' > "${tmp}/bin/mindful"
  chmod +x "${tmp}/bin/mindful"
  output=$(MINDFUL_OWNER_LOG="${tmp}/owner.log" run_health "$tmp" --skip-noctalia-ipc 2>&1) || fail "healthy owner delegation failed: $output"
  [[ -f "${tmp}/owner.log" && "$(<"${tmp}/owner.log")" == 'runtime check --json' ]] || fail "health did not delegate exactly once to HOME/bin/mindful"
}

test_mindful_owner_failure_is_a_health_failure() {
  local tmp output rc=0
  tmp=$(make_tmpdir); register_tmp_cleanup "$tmp"
  prepare_mindful_owner_fixture "$tmp"
  output=$(MINDFUL_OWNER_LOG="${tmp}/owner.log" MINDFUL_OWNER_STATUS=1 run_health "$tmp" --skip-noctalia-ipc 2>&1) || rc=$?
  (( rc != 0 )) || fail "health ignored the owner runtime failure"
  [[ -f "${tmp}/owner.log" ]] || fail "health did not invoke the owner inspector"
  [[ "$output" == *'Mindful runtime check failed'* ]] || fail "health lost the owner failure: $output"
}

test_mindful_owner_skip_systemd_keeps_launcher_probe() {
  local tmp output rc=0
  tmp=$(make_tmpdir); register_tmp_cleanup "$tmp"
  prepare_mindful_owner_fixture "$tmp"
  output=$(MINDFUL_OWNER_LOG="${tmp}/owner.log" SYSTEMCTL_LOG="${tmp}/systemctl.log" run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || fail "valid owner launcher failed under skip: $output"
  [[ ! -e "${tmp}/owner.log" && ! -e "${tmp}/systemctl.log" ]] || fail "skip route invoked a bus-dependent check"
  rm "${tmp}/owner/bin/mindful"
  output=$(MINDFUL_OWNER_LOG="${tmp}/owner.log" SYSTEMCTL_LOG="${tmp}/systemctl.log" run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || rc=$?
  (( rc != 0 )) || fail "skip route accepted a dangling Mindful launcher"
  [[ "$output" == *'Mindful launcher'* ]] || fail "skip route did not identify the broken launcher: $output"
  [[ ! -e "${tmp}/owner.log" && ! -e "${tmp}/systemctl.log" ]] || fail "broken skip route called an inspector"
}

test_mindful_partial_markers_cannot_hide_a_missing_launcher() {
  local tmp marker output rc
  tmp=$(make_tmpdir); register_tmp_cleanup "$tmp"
  prepare_mindful_owner_fixture "$tmp"
  rm "${tmp}/home/bin/mindful"
  # Fresh setup no longer creates any donor v6 runtime artifact.
  for marker in mindful-web.service mindful-backup.service mindful-backup.timer; do
    rm -f "${tmp}/config/systemd/user/$marker"
  done
  for marker in \
    "${tmp}/home/bin/mindful" "${tmp}/home/bin/mindful-tui" \
    "${tmp}/home/bin/mindful-release" "${tmp}/home/bin/mindful-backup.mjs" \
    "${tmp}/home/bin/mindful-scratch" "${tmp}/home/bin/mindful-scratch-op" \
    "${tmp}/data/mindful-runtime/current" "${tmp}/home/.local/share/mindful/current" \
    "${tmp}/config/systemd/user/mindful-web.service" \
    "${tmp}/config/systemd/user/mindful-backup.service" \
    "${tmp}/config/systemd/user/mindful-backup.timer" \
    "${tmp}/config/systemd/user/default.target.wants/mindful-web.service" \
    "${tmp}/config/systemd/user/timers.target.wants/mindful-backup.timer"; do
    mkdir -p "${marker:h}"
    ln -s "${tmp}/missing" "$marker"
    rc=0
    output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || rc=$?
    (( rc != 0 )) && [[ "$output" == *'Mindful launcher'* ]] || fail "partial marker was skipped: $marker: $output"
    rm "$marker"
  done
}

test_setup_keeps_owner_links_and_never_recreates_donor_runtime() {
  local tmp name before
  tmp=$(make_tmpdir); register_tmp_cleanup "$tmp"
  prepare_mindful_owner_fixture "$tmp"
  before=$(readlink "${tmp}/home/bin/mindful")
  run_setup "$tmp" --link-only --headless --only shell,systemd >/dev/null
  [[ "$(readlink "${tmp}/home/bin/mindful")" == "$before" ]] || fail "setup replaced an owner launcher"
  for name in mindful-tui mindful-release mindful-backup.mjs; do
    [[ ! -e "${tmp}/home/bin/$name" && ! -L "${tmp}/home/bin/$name" ]] || fail "setup recreated donor $name"
  done
  for name in mindful-web.service mindful-backup.service mindful-backup.timer; do
    [[ ! -e "${tmp}/config/systemd/user/$name" && ! -L "${tmp}/config/systemd/user/$name" ]] || fail "setup recreated donor $name"
  done
}

test_setup_and_health_link_registered_ohai_without_toast_template() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config" "${tmp}/data"
  OHAI_SOURCE_PRESENT=false seed_external_checkouts "$tmp"
  cat > "${tmp}/bin/hostname" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${PRISM_TEST_HOSTNAME:-dotfiles-test-unconfigured}"
EOF
  chmod +x "${tmp}/bin/hostname"

  mkdir -p "${tmp}/home/d/ohai/toasts/templates/noctalia"
  printf 'retired template\n' > "${tmp}/home/d/ohai/toasts/templates/noctalia/ohai-toasts-theme.toml"
  output=$(run_fixture_command "$tmp" \
    DOTFILES_OPENCODE_RUNTIME_SOURCE="${tmp}/opencode-runtime-source" \
    bash "${repo_root}/setup.sh" --link-only --only app-config 2>&1) || \
    fail "setup failed when registered ohai lacks src/shell.qml: ${output}"
  [[ ! -e "${tmp}/config/dotfiles/ohai" && ! -L "${tmp}/config/dotfiles/ohai" ]] || \
    fail "setup linked dotfiles/ohai from a checkout lacking src/shell.qml"

  mkdir -p "${tmp}/home/d/ohai/src"
  touch "${tmp}/home/d/ohai/src/shell.qml"
  output=$(run_fixture_command "$tmp" \
    DOTFILES_OPENCODE_RUNTIME_SOURCE="${tmp}/opencode-runtime-source" \
    bash "${repo_root}/setup.sh" --link-only --only app-config 2>&1) || \
    fail "setup failed with registered ohai checkout: ${output}"
  [[ -L "${tmp}/config/dotfiles/ohai" && \
    "$(readlink "${tmp}/config/dotfiles/ohai")" == "${tmp}/home/d/ohai" ]] || \
    fail "setup did not link dotfiles/ohai to the registered ohai checkout"

  prepare_health_fixture "$tmp"
  output=$(run_health "$tmp" --skip-systemd --skip-noctalia-ipc 2>&1) || \
    fail "dotfiles-health failed with retired ohai_toasts removed: ${output}"
  for retired in ohai ohai_toasts; do
    ! print -r -- "$output" | rg -q "Noctalia user template: ${retired}($|[[:space:]])" || \
      fail "dotfiles-health still checks retired Noctalia user template ${retired}: ${output}"
  done
}

test_tasks_stub_answers_single_and_multi_prefix_resolve_and_rejects_unknown_calls() {
  local tmp stdout_file stderr_file rc
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config/tasks" "${tmp}/bin"
  install_test_stubs "$tmp"
  cat > "${tmp}/config/tasks/projects.toml" <<EOF
alpha = "${tmp}/alpha"
beta = { routed = "${tmp}/beta" }
EOF

  stdout_file="${tmp}/stdout"
  stderr_file="${tmp}/stderr"
  run_tasks_stub() {
    : > "$stdout_file"
    : > "$stderr_file"
    env -i HOME="${tmp}/home" XDG_CONFIG_HOME="${tmp}/config" PATH="/usr/bin:/bin" "$@" \
      "${tmp}/bin/tasks" "${stub_args[@]}" >"$stdout_file" 2>"$stderr_file"
  }
  {
    # 1. Single-prefix resolve form
    local -a stub_args=(resolve alpha --json)
    run_tasks_stub || fail "single-prefix resolve failed: $(<"$stderr_file")"
    python3 - "$stdout_file" "${tmp}/alpha" <<'PY' || fail "single-prefix resolve output mismatch: $(<"$stdout_file")"
import json, pathlib, sys
data = json.loads(pathlib.Path(sys.argv[1]).read_text())
assert data == {
    "results": [{
        "input": "alpha", "kind": "prefix", "prefix": "alpha",
        "status": "resolved", "root": sys.argv[2], "checkout": sys.argv[2],
    }],
    "warnings": [],
}, data
PY

    # 2. Multi-prefix resolve form preserves order across unregistered, routed, resolved, and leading-dash inputs after --
    stub_args=(resolve --json -- gamma beta alpha -dash)
    run_tasks_stub || fail "multi-prefix resolve failed: $(<"$stderr_file")"
    python3 - "$stdout_file" "${tmp}/alpha" "${tmp}/beta" <<'PY' || fail "multi-prefix resolve output mismatch: $(<"$stdout_file")"
import json, pathlib, sys
data = json.loads(pathlib.Path(sys.argv[1]).read_text())
assert data == {
    "results": [
        {"input": "gamma", "kind": "prefix", "prefix": "gamma", "status": "unregistered"},
        {"input": "beta", "kind": "prefix", "prefix": "beta", "status": "unregistered",
         "checkout": sys.argv[3], "routed": {"prefix": "beta", "records_host": "elsewhere"}},
        {"input": "alpha", "kind": "prefix", "prefix": "alpha", "status": "resolved",
         "root": sys.argv[2], "checkout": sys.argv[2]},
        {"input": "-dash", "kind": "prefix", "prefix": "-dash", "status": "unregistered"},
    ],
    "warnings": [],
}, data
PY

    # 3. TASKS_STUB_ONLY applies to multi-prefix resolve (allowed, non-first disallowed, empty allowlist)
    stub_args=(resolve --json -- alpha beta)
    run_tasks_stub TASKS_STUB_ONLY="alpha beta" || fail "multi-prefix resolve failed with matching TASKS_STUB_ONLY: $(<"$stderr_file")"
    rc=0
    run_tasks_stub TASKS_STUB_ONLY="alpha" || rc=$?
    (( rc != 0 )) || fail "multi-prefix resolve succeeded despite disallowed non-first prefix"
    [[ ! -s "$stdout_file" ]] || fail "disallowed multi-prefix resolve wrote stdout: $(<"$stdout_file")"
    [[ "$(<"$stderr_file")" == *"beta"* ]] || fail "disallowed multi-prefix resolve stderr missed prefix: $(<"$stderr_file")"

    stub_args=(resolve --json -- alpha)
    rc=0
    run_tasks_stub TASKS_STUB_ONLY="" || rc=$?
    (( rc != 0 )) || fail "multi-prefix resolve succeeded with empty TASKS_STUB_ONLY"
    [[ ! -s "$stdout_file" ]] || fail "empty TASKS_STUB_ONLY wrote stdout: $(<"$stdout_file")"
    [[ "$(<"$stderr_file")" == *"alpha"* ]] || fail "empty TASKS_STUB_ONLY stderr missed prefix: $(<"$stderr_file")"

    # 4. TASKS_STUB_MODE applies to multi-prefix resolve
    stub_args=(resolve --json -- alpha beta)
    run_tasks_stub TASKS_STUB_MODE=resolve_notice || fail "resolve_notice failed on multi-prefix: $(<"$stderr_file")"
    [[ "$(<"$stderr_file")" == "tasks: simulated notice" ]] || fail "resolve_notice stderr unexpected: $(<"$stderr_file")"
    python3 - "$stdout_file" <<'PY' || fail "resolve_notice stdout invalid: $(<"$stdout_file")"
import json, pathlib, sys
data = json.loads(pathlib.Path(sys.argv[1]).read_text())
assert [r["input"] for r in data["results"]] == ["alpha", "beta"], data
PY

    rc=0
    run_tasks_stub TASKS_STUB_MODE=nonzero || rc=$?
    (( rc != 0 )) || fail "nonzero mode exited 0 on multi-prefix"
    [[ ! -s "$stdout_file" && "$(<"$stderr_file")" == *"simulated registry error"* ]] || \
      fail "nonzero mode output unexpected: out=$(<"$stdout_file") err=$(<"$stderr_file")"

    run_tasks_stub TASKS_STUB_MODE=bad_json || fail "bad_json mode exited nonzero"
    [[ "$(<"$stdout_file")" == "{invalid json" ]] || fail "bad_json output unexpected: $(<"$stdout_file")"

    run_tasks_stub TASKS_STUB_MODE=bare_list || fail "bare_list mode exited nonzero"
    [[ "$(<"$stdout_file")" == "[]" ]] || fail "bare_list output unexpected: $(<"$stdout_file")"

    # 5. Unrecognized calls fail with a message instead of exiting 0 silently
    local bad_case
    for bad_case in \
      "" \
      "bogus" \
      "resolve" \
      "resolve --json" \
      "resolve --json --" \
      "resolve alpha" \
      "resolve -- --json" \
      "resolve --bad --json" \
      "resolve --json alpha"
    do
      stub_args=(${=bad_case})
      rc=0
      run_tasks_stub || rc=$?
      (( rc != 0 )) || fail "unrecognized tasks call '${bad_case}' exited 0 silently"
      [[ ! -s "$stdout_file" ]] || fail "unrecognized tasks call '${bad_case}' wrote stdout: $(<"$stdout_file")"
      [[ -s "$stderr_file" ]] || fail "unrecognized tasks call '${bad_case}' wrote no error message"
    done
  } always {
    unfunction run_tasks_stub 2>/dev/null || true
  }
}

run_suite_cases "${0:A}" "setup and health tests" "$@"
