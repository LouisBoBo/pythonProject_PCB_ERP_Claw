#!/usr/bin/env python3
"""
生产级一键启动 / 健康检查

用法:
  python start_all.py              # 健康检查后启动前后端（可选拉起 MCP）
  python start_all.py --check      # 仅健康检查
  python start_all.py --with-mcp   # 同时启动 ERP MCP Server
  python start_all.py --skip-deps  # 跳过依赖探测直接启动

环境变量见 .env.example / agent.settings
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"


def _ensure_path():
    sys.path.insert(0, str(SRC))
    os.environ["PYTHONPATH"] = str(SRC) + os.pathsep + os.environ.get("PYTHONPATH", "")


def load_settings():
    _ensure_path()
    from agent.settings import settings

    return settings


def print_header(title: str):
    print()
    print("=" * 64)
    print(f"  {title}")
    print("=" * 64)


def run_health_check(strict: bool = False) -> bool:
    """探测 Mongo / Sandbox / MCP / Java ERP。"""
    _ensure_path()
    from api_view.health_deps import collect_dependency_status

    print_header("依赖健康检查")
    result = collect_dependency_status()
    deps = result["dependencies"]
    for name, info in deps.items():
        ok = info.get("ok")
        mark = "OK" if ok else "FAIL"
        extra = info.get("error") or info.get("url") or info.get("db") or ""
        print(f"  [{mark:4}] {name:10} {extra}")

    print(f"  critical_ok = {result['critical_ok']}  degraded = {result['degraded']}")
    if strict and not result["critical_ok"]:
        print("[ERROR] 关键依赖不可用，中止启动（可用 --skip-deps 强制继续）")
        return False
    if not result["critical_ok"]:
        print("[WARN] 关键依赖不可用，将尝试继续（ALLOW_DEGRADED_START / --skip-deps）")
    return True


def _pipe_output(proc: subprocess.Popen, prefix: str):
    def _run():
        try:
            for line in proc.stdout:
                if not line:
                    continue
                text = line.decode("utf-8", errors="replace").rstrip()
                print(f"[{prefix}] {text}")
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def start_mcp(settings) -> subprocess.Popen | None:
    print("[MCP] Starting ERP MCP Server...")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_server.server_main"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=1,
    )
    _pipe_output(proc, "MCP")
    return proc


def start_backend(settings) -> subprocess.Popen:
    port = settings.backend_port
    print(f"[Backend] Starting FastAPI on :{port} ...")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "api_view.web_main:app",
            "--reload",
            "--host",
            "0.0.0.0",
            "--port",
            str(port),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=1,
    )
    _pipe_output(proc, "Backend")
    return proc


def wait_backend(settings, max_wait: int = 180) -> bool:
    import json

    url = f"http://127.0.0.1:{settings.backend_port}/health"
    print(f"[System] Waiting for backend ready: {url}")
    start = time.time()
    while time.time() - start < max_wait:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                if resp.status != 200:
                    continue
                body = resp.read().decode("utf-8", errors="replace")
                try:
                    data = json.loads(body)
                    runtime = data.get("runtime") or {}
                    if runtime.get("ready") is True:
                        print("[System] Backend is ready")
                        return True
                    # 兼容旧健康检查无 runtime.ready
                    if "runtime" not in data and data.get("status") in ("healthy", "degraded"):
                        print("[System] Backend is ready")
                        return True
                except json.JSONDecodeError:
                    if "healthy" in body:
                        print("[System] Backend is ready")
                        return True
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        elapsed = int(time.time() - start)
        if elapsed % 10 < 2:
            print(f"[System] Waiting... ({elapsed}s / {max_wait}s)")
        time.sleep(2)
    return False


def start_frontend(settings) -> subprocess.Popen | None:
    frontend_dir = ROOT / "frontend"
    if not (frontend_dir / "node_modules").exists():
        print("[Frontend] Installing npm dependencies...")
        result = subprocess.run(
            ["npm", "install"],
            cwd=str(frontend_dir),
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print("[Frontend] npm install failed:")
            print(result.stderr)
            return None

    print(f"[Frontend] Starting Vite on :{settings.frontend_port} ...")
    env = os.environ.copy()
    # vite.config 内端口以配置为准；通过环境变量可选覆盖
    env.setdefault("VITE_PORT", str(settings.frontend_port))
    proc = subprocess.Popen(
        ["npm", "run", "dev"],
        cwd=str(frontend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=1,
    )
    _pipe_output(proc, "Frontend")
    return proc


def terminate(proc: subprocess.Popen | None):
    if not proc:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def main():
    parser = argparse.ArgumentParser(description="ERP OpenClaw 一键启动 / 健康检查")
    parser.add_argument("--check", action="store_true", help="仅执行健康检查后退出")
    parser.add_argument("--with-mcp", action="store_true", help="同时启动 ERP MCP Server")
    parser.add_argument("--skip-deps", action="store_true", help="跳过依赖健康检查")
    parser.add_argument("--strict", action="store_true", help="关键依赖失败则不启动")
    args = parser.parse_args()

    settings = load_settings()
    print_header("江西中软 PCB 采购智能助手 · 启动器")
    print(f"  sandbox = {settings.sandbox_domain}")
    print(f"  mcp     = {settings.mcp_erp_url}")
    print(f"  erp     = {settings.java_api_base_url}")
    print(f"  auth    = {settings.auth_enabled}")

    if not args.skip_deps:
        ok = run_health_check(strict=False)
        if args.check:
            sys.exit(0 if collect_ok() else 1)
        if args.strict and not ok:
            # run_health_check 在 critical 失败时仍返回 True（除非 strict）；此处再判
            if not collect_ok():
                print("[ERROR] --strict：关键依赖不可用，中止启动")
                sys.exit(1)
    elif args.check:
        run_health_check(strict=False)
        sys.exit(0 if collect_ok() else 1)

    procs: list[subprocess.Popen] = []

    def cleanup(*_):
        print("\n[System] Stopping services...")
        for p in procs:
            terminate(p)
        print("[System] All stopped")
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    try:
        if args.with_mcp:
            mcp = start_mcp(settings)
            if mcp:
                procs.append(mcp)
            time.sleep(2)

        backend = start_backend(settings)
        procs.append(backend)

        if not wait_backend(settings, max_wait=180):
            print("[ERROR] Backend failed to become ready within 180s")
            cleanup()

        frontend = start_frontend(settings)
        if frontend:
            procs.append(frontend)

        print_header("启动成功")
        print(f"  Frontend : http://localhost:{settings.frontend_port}")
        print(f"  API      : http://localhost:{settings.backend_port}")
        print(f"  Docs     : http://localhost:{settings.backend_port}/docs")
        print(f"  Health   : http://localhost:{settings.backend_port}/health")
        print("  默认账号 : Louis / Louis123（AUTH_USERS 可改）")
        print("  Ctrl+C 停止全部服务")
        print("=" * 64)

        while True:
            time.sleep(1)
            for p in procs:
                if p.poll() is not None:
                    print(f"[WARN] Process exited code={p.returncode}")
    except KeyboardInterrupt:
        cleanup()


def collect_ok() -> bool:
    _ensure_path()
    from api_view.health_deps import collect_dependency_status

    return collect_dependency_status()["critical_ok"]


if __name__ == "__main__":
    main()
