#!/bin/zsh
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

osacompile -l JavaScript -o "$SCRIPT_DIR/1C Sales Agent.app" "$SCRIPT_DIR/1C Sales Agent Launcher.js"
osacompile -l JavaScript -o "$SCRIPT_DIR/1C Sales Agent Stop.app" "$SCRIPT_DIR/1C Sales Agent Stop.js"

echo "Готово:"
echo "  $SCRIPT_DIR/1C Sales Agent.app"
echo "  $SCRIPT_DIR/1C Sales Agent Stop.app"
