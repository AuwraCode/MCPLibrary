#!/usr/bin/env bash
# health-check.sh
# ---------------
# For every subdirectory in this MCP library that contains a server.py:
#   1. Attempts a Python import to catch syntax errors and missing deps
#   2. Reports whether the server is registered in Claude Code
#
# Exit code: 0 if all servers import cleanly, 1 if any import fails.
#
# Usage:
#   bash ~/Documents/MCP/health-check.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ---- colours ----------------------------------------------------------------
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
RESET='\033[0m'

ok()   { echo -e "  ${GREEN}✓${RESET}  $*"; }
fail() { echo -e "  ${RED}✗${RESET}  $*"; }
warn() { echo -e "  ${YELLOW}?${RESET}  $*"; }

# ---- discover servers -------------------------------------------------------
mapfile -t server_dirs < <(
  for d in "$SCRIPT_DIR"/*/; do
    [[ -f "${d}server.py" ]] && echo "$d"
  done | sort
)

if [[ ${#server_dirs[@]} -eq 0 ]]; then
  echo "No servers found in $SCRIPT_DIR"
  exit 0
fi

# ---- fetch registered server names from Claude Code ------------------------
registered_names=""
if command -v claude &>/dev/null; then
  registered_names=$(
    claude mcp list 2>/dev/null \
      | grep -v '^Checking' \
      | grep -v '^\s*$' \
      | awk -F': ' '{print $1}' \
      | sed 's/^[[:space:]]*//' \
      || true
  )
fi

# ---- header -----------------------------------------------------------------
echo ""
echo -e "${BOLD}MCP Library Health Check${RESET}"
echo -e "Library : $SCRIPT_DIR"
echo -e "Python  : $(python3 --version 2>&1)"
echo ""
printf "%-28s  %-12s  %-14s\n" "SERVER" "IMPORT" "CLAUDE CODE"
printf "%-28s  %-12s  %-14s\n" "──────────────────────────" "──────────" "────────────"

# ---- check each server ------------------------------------------------------
any_failed=0

for server_dir in "${server_dirs[@]}"; do
  server_name="$(basename "$server_dir")"
  server_py="${server_dir}server.py"

  # -- import test --
  import_status=""
  import_detail=""
  if python3 -c "
import sys, importlib.util
sys.path.insert(0, '${server_dir}')
spec = importlib.util.spec_from_file_location('_chk', '${server_py}')
mod  = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
" 2>/tmp/mcp_hc_err; then
    import_status="ok"
  else
    import_status="error"
    import_detail="$(cat /tmp/mcp_hc_err | tail -3)"
    any_failed=1
  fi

  # -- registration check --
  reg_status=""
  if [[ -z "$registered_names" ]]; then
    reg_status="unknown"
  elif echo "$registered_names" | grep -qx "$server_name"; then
    reg_status="registered"
  else
    reg_status="not registered"
  fi

  # -- print row --
  import_col=""
  reg_col=""

  if   [[ "$import_status" == "ok"    ]]; then import_col="${GREEN}OK${RESET}"
  else                                          import_col="${RED}ERROR${RESET}"; fi

  if   [[ "$reg_status" == "registered"     ]]; then reg_col="${GREEN}registered${RESET}"
  elif [[ "$reg_status" == "not registered" ]]; then reg_col="${YELLOW}not registered${RESET}"
  else                                               reg_col="${YELLOW}unknown${RESET}"; fi

  printf "%-28s  " "$server_name"
  printf "%-22b  " "$import_col"
  printf "%-24b\n"  "$reg_col"

  # Print error detail under the row if import failed
  if [[ -n "$import_detail" ]]; then
    echo ""
    while IFS= read -r line; do
      echo "           ${RED}${line}${RESET}"
    done <<< "$import_detail"
    echo ""
  fi
done

# ---- footer -----------------------------------------------------------------
echo ""

if [[ $any_failed -eq 0 ]]; then
  echo -e "${GREEN}${BOLD}All servers imported successfully.${RESET}"
else
  echo -e "${RED}${BOLD}One or more servers failed to import. Fix errors above before registering.${RESET}"
fi

echo ""
echo "To register unregistered servers:"
echo "  bash $SCRIPT_DIR/add-to-claude.sh --apply"
echo ""

exit $any_failed
