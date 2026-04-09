#!/usr/bin/env bash
# Install shared dependencies for all MCP servers
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Installing shared MCP dependencies..."
pip install -r "$SCRIPT_DIR/requirements.txt"

echo ""
echo "Done. All dependencies installed."
