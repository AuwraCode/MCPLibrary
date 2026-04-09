#!/usr/bin/env bash
# add-to-claude.sh
# ----------------
# Scans this MCP library for server subdirectories and registers any that are
# not yet known to Claude Code.
#
# Usage:
#   bash add-to-claude.sh              # dry-run: show what would be added
#   bash add-to-claude.sh --apply      # actually register new servers
#   bash add-to-claude.sh --scope user # set config scope (local|user|project)
#                                        default: user
#
# A "server subdirectory" is any immediate child of this repo that contains
# a file named server.py.
#
# The server name is taken from the directory name (e.g. project-memory/).
# Servers already registered in `claude mcp list` are skipped.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ---- defaults ---------------------------------------------------------------
DRY_RUN=true
SCOPE="user"

# ---- argument parsing -------------------------------------------------------
for arg in "$@"; do
  case "$arg" in
    --apply)        DRY_RUN=false ;;
    --scope)        ;;   # handled below with shift-style parsing
    --scope=*)      SCOPE="${arg#--scope=}" ;;
    --scope\ *)     ;;
    -h|--help)
      sed -n '2,20p' "$0" | sed 's/^# \?//'
      exit 0
      ;;
  esac
done
# capture --scope <value> (two-token form)
prev=""
for i in "$@"; do
  if [[ "$prev" == "--scope" ]]; then SCOPE="$i"; fi
  prev="$i"
done

# ---- validate scope ---------------------------------------------------------
case "$SCOPE" in
  local|user|project) ;;
  *)
    echo "ERROR: --scope must be one of: local, user, project (got '$SCOPE')" >&2
    exit 1
    ;;
esac

# ---- discover servers -------------------------------------------------------
declare -a to_add=()
declare -a already_registered=()

# Build a list of currently registered server names (one per line)
registered_names=$(claude mcp list 2>/dev/null \
  | grep -v '^Checking' \
  | grep -v '^\s*$' \
  | awk -F': ' '{print $1}' \
  | sed 's/^[[:space:]]*//' \
  || true)

for server_dir in "$SCRIPT_DIR"/*/; do
  [[ -f "${server_dir}server.py" ]] || continue

  server_name="$(basename "$server_dir")"
  server_py="${server_dir}server.py"

  if echo "$registered_names" | grep -qx "$server_name"; then
    already_registered+=("$server_name")
  else
    to_add+=("$server_name|$server_py")
  fi
done

# ---- report -----------------------------------------------------------------
echo "MCP Library: $SCRIPT_DIR"
echo "Config scope: $SCOPE"
echo ""

if [[ ${#already_registered[@]} -gt 0 ]]; then
  echo "Already registered (skipped):"
  for name in "${already_registered[@]}"; do
    echo "  ✓ $name"
  done
  echo ""
fi

if [[ ${#to_add[@]} -eq 0 ]]; then
  echo "Nothing to add — all servers are already registered."
  exit 0
fi

echo "Servers to add:"
for entry in "${to_add[@]}"; do
  name="${entry%%|*}"
  path="${entry##*|}"
  echo "  + $name  →  $path"
done
echo ""

# ---- apply ------------------------------------------------------------------
if $DRY_RUN; then
  echo "Dry run. Pass --apply to register the servers above."
  exit 0
fi

echo "Registering servers..."
for entry in "${to_add[@]}"; do
  name="${entry%%|*}"
  path="${entry##*|}"

  if claude mcp add --scope "$SCOPE" "$name" -- python3 "$path"; then
    echo "  ✓ Registered: $name"
  else
    echo "  ✗ Failed:     $name" >&2
  fi
done

echo ""
echo "Done. Run 'claude mcp list' to verify."
