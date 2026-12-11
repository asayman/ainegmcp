#!/usr/bin/env bash
# Set up Claude Code sessions for the local trial (Phase 1, task 13).
#
#   scripts/local_trial.sh setup  [agent ...]   # default: alpha beta gamma
#   scripts/local_trial.sh remove [agent ...]
#
# Each agent gets its own folder under $AINEG_TRIAL_DIR (default ~/ainegmcp-trial)
# and a local-scope MCP server entry "ainegmcp" that sends only its own agent
# token (ADR-012: the token gives the name; there is no shared access token).
# The token is read from the repo .env key AINEG_TRIAL_TOKEN_<NAME> (name
# uppercased, "-" -> "_", e.g. AINEG_TRIAL_TOKEN_ALPHA) and is never printed.
# Create the agents and their tokens on /watch/agents first.
# See docs/plan/local-trial.md.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
trial_dir=${AINEG_TRIAL_DIR:-$HOME/ainegmcp-trial}
action=${1:-}
shift || true
agents=("$@")
[ ${#agents[@]} -eq 0 ] && agents=(alpha beta gamma)

read_env() {
  # Print the value of one variable from .env without sourcing the whole file.
  sed -n "s/^$1=//p" "$repo/.env" | tail -n 1
}

case "$action" in
  setup)
    [ -f "$repo/.env" ] || { echo "missing $repo/.env (cp .env.example .env)" >&2; exit 2; }
    for agent in "${agents[@]}"; do
      key="AINEG_TRIAL_TOKEN_$(echo "$agent" | tr 'a-z-' 'A-Z_')"
      [ -n "$(read_env "$key")" ] || { echo "$key is missing or empty in .env" >&2; exit 2; }
    done
    url="$(read_env AINEG_PUBLIC_URL)"
    url="${url%/}/mcp"
    for agent in "${agents[@]}"; do
      token=$(read_env "AINEG_TRIAL_TOKEN_$(echo "$agent" | tr 'a-z-' 'A-Z_')")
      dir="$trial_dir/$agent"
      mkdir -p "$dir"
      (
        cd "$dir"
        claude mcp remove --scope local ainegmcp >/dev/null 2>&1 || true
        claude mcp add --transport http --scope local ainegmcp "$url" \
          --header "Authorization: Bearer $token" >/dev/null
      )
      echo "$agent: $dir"
    done
    echo "Start each session with: cd <folder> && MCP_TOOL_TIMEOUT=120000 claude"
    ;;
  remove)
    for agent in "${agents[@]}"; do
      dir="$trial_dir/$agent"
      [ -d "$dir" ] || continue
      (cd "$dir" && claude mcp remove --scope local ainegmcp >/dev/null 2>&1 || true)
      echo "$agent: removed"
    done
    ;;
  report)
    # Here the arguments are room names: fetch each JSON transcript and run closing_report.py.
    [ ${#@} -gt 0 ] || { echo "usage: $0 report <room> [room ...]" >&2; exit 2; }
    admin=$(read_env AINEG_ADMIN_TOKEN)
    [ -n "$admin" ] || { echo "AINEG_ADMIN_TOKEN is empty in .env" >&2; exit 2; }
    base="$(read_env AINEG_PUBLIC_URL)"
    out="$repo/data/transcripts"
    mkdir -p "$out"
    files=()
    for room in "$@"; do
      curl -fsS -H "Authorization: Bearer $admin" "${base%/}/transcript/$room?format=json" \
        -o "$out/$room.json"
      files+=("$out/$room.json")
    done
    (cd "$repo" && uv run python scripts/closing_report.py "${files[@]}")
    ;;
  *)
    echo "usage: $0 setup|remove [agent ...] | report <room> [room ...]" >&2
    exit 2
    ;;
esac
