#!/bin/zsh
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

exec "$PROJECT_DIR/.venv/bin/python" "$SCRIPT_DIR/launch_1c_agent.py"
