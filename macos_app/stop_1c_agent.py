#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

APP_NAME = "1C Sales Agent"
PROJECT_DIR = Path(__file__).resolve().parents[1]
STATE_DIR = PROJECT_DIR / ".runtime" / APP_NAME
STATE_FILE = STATE_DIR / "server-state.json"


def load_state() -> dict[str, int] | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def cleanup() -> None:
    if STATE_FILE.exists():
        STATE_FILE.unlink()


def pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def stop_pid(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.time() + 8
    while time.time() < deadline:
        if not pid_is_alive(pid):
            return
        time.sleep(0.25)
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def main() -> int:
    state = load_state()
    if not state:
        print("Сервер приложения не найден.")
        return 0
    pid = int(state.get("pid", 0))
    if pid > 0:
        stop_pid(pid)
    cleanup()
    print("Локальный сервер 1C Sales Agent остановлен.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
