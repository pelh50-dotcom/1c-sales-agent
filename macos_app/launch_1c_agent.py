#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "1C Sales Agent"
PROJECT_DIR = Path(__file__).resolve().parents[1]
STATE_DIR = PROJECT_DIR / ".runtime" / APP_NAME
STATE_FILE = STATE_DIR / "server-state.json"
LOG_FILE = STATE_DIR / "server.log"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("ONEC_AGENT_PORT", "8000"))
HEALTH_TIMEOUT_SECONDS = 25.0


def ensure_runtime() -> tuple[Path, Path]:
    python_bin = PROJECT_DIR / ".venv" / "bin" / "python"
    if not python_bin.exists():
        raise RuntimeError(
            "Не найден Python внутри .venv. Сначала создайте виртуальное окружение и установите зависимости."
        )
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return python_bin, PROJECT_DIR


def health_url(port: int) -> str:
    return f"http://{DEFAULT_HOST}:{port}/health"


def is_healthy(port: int) -> bool:
    try:
        with urllib.request.urlopen(health_url(port), timeout=1.5) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def port_is_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex((DEFAULT_HOST, port)) != 0


def find_free_port(start_port: int) -> int:
    for port in range(start_port, start_port + 50):
        if port_is_available(port):
            return port
    raise RuntimeError("Не удалось подобрать свободный локальный порт для запуска приложения.")


def load_state() -> dict[str, int] | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_state(pid: int, port: int) -> None:
    payload = {"pid": pid, "port": port, "started_at": int(time.time())}
    STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def open_dashboard(port: int) -> None:
    if os.environ.get("ONEC_AGENT_SKIP_BROWSER") == "1":
        return
    webbrowser.open_new_tab(f"http://{DEFAULT_HOST}:{port}/")


def wait_until_healthy(port: int, deadline_seconds: float) -> None:
    deadline = time.time() + deadline_seconds
    while time.time() < deadline:
        if is_healthy(port):
            return
        time.sleep(0.5)
    raise RuntimeError(f"Локальный сервер не успел подняться. Проверьте лог в {LOG_FILE}.")


def start_server(python_bin: Path, project_dir: Path, port: int) -> int:
    log_handle = LOG_FILE.open("a", encoding="utf-8")
    env = os.environ.copy()
    env["APP_ENV"] = "local"
    env["AUTH_SECURE_COOKIE"] = "false"
    process = subprocess.Popen(
        [
            str(python_bin),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            DEFAULT_HOST,
            "--port",
            str(port),
        ],
        cwd=project_dir,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log_handle,
        stderr=log_handle,
        start_new_session=True,
    )
    return process.pid


def main() -> int:
    python_bin, project_dir = ensure_runtime()
    existing_state = load_state()
    if existing_state and is_healthy(existing_state.get("port", 0)):
        open_dashboard(existing_state["port"])
        print(f"Использую уже запущенный сервер на порту {existing_state['port']}.")
        return 0

    port = find_free_port(DEFAULT_PORT)
    pid = start_server(python_bin, project_dir, port)
    save_state(pid, port)
    wait_until_healthy(port, HEALTH_TIMEOUT_SECONDS)
    open_dashboard(port)
    print(f"Приложение запущено: http://{DEFAULT_HOST}:{port}/")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
