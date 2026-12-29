"""Run the API, worker, and web portal as one local development stack."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


def find_repository_root(start: Path | None = None) -> Path:
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / "apps" / "web" / "package.json").is_file():
            return candidate
    raise RuntimeError("Cannot locate the bi-agent repository root")


def load_env_file(path: Path, target: dict[str, str] | None = None) -> None:
    destination = target if target is not None else os.environ
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").lstrip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key:
            continue
        decoded = value.strip()
        if len(decoded) >= 2 and decoded[0] == decoded[-1] and decoded[0] in {"'", '"'}:
            decoded = decoded[1:-1]
        destination.setdefault(key, decoded)


def main() -> None:
    try:
        root = find_repository_root()
        load_env_file(root / ".env")
        run_stack(root)
    except KeyboardInterrupt:
        print("\nLocal bi-agent stack stopped.")
    except RuntimeError as exc:
        print(f"Unable to start local stack: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def run_stack(root: Path) -> None:
    env = _runtime_environment(root)
    api_port = int(env["BI_API_PORT"])
    web_port = int(env["BI_WEB_PORT"])
    api_host = env["BI_API_HOST"]
    health_host = "127.0.0.1" if api_host in {"0.0.0.0", "::"} else api_host
    api_url = f"http://{health_host}:{api_port}"
    web_url = f"http://127.0.0.1:{web_port}"

    processes: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        api = _start_process(
            "API",
            [sys.executable, "-m", "bi_agent_api"],
            cwd=root,
            env=env,
        )
        processes.append(("API", api))
        _wait_until_ready(api, f"{api_url}/health", timeout_seconds=30.0)

        worker = _start_process(
            "worker",
            _worker_command(env["BI_WORKER_POLL_SECONDS"]),
            cwd=root,
            env=env,
        )
        processes.append(("worker", worker))

        web = _start_process(
            "Web",
            [_web_binary(root), "dev", "--webpack", "-p", str(web_port)],
            cwd=root / "apps" / "web",
            env=env,
        )
        processes.append(("Web", web))
        _wait_until_ready(web, web_url, timeout_seconds=60.0)

        print("\nbi-agent local stack is ready")
        print(f"  Portal: {web_url}")
        print(f"  API:    {api_url}")
        print(f"  Docs:   {api_url}/docs")
        print(f"  Data:   {env['BI_CONTROL_DATABASE_URL']}")
        analytics_backend = env.get("BI_ANALYTICS_BACKEND", "duckdb").lower()
        if analytics_backend == "duckdb":
            print(f"          {env['BI_DUCKDB_PATH']}")
        else:
            print(f"          analytics backend: {analytics_backend}")
        print("Press Ctrl-C to stop API, worker, and Web.")

        while True:
            for name, process in processes:
                exit_code = process.poll()
                if exit_code is not None:
                    raise RuntimeError(
                        f"{name} exited unexpectedly with code {exit_code}"
                    )
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping local bi-agent stack...")
    finally:
        for _name, process in reversed(processes):
            _stop_process(process)


def _runtime_environment(root: Path) -> dict[str, str]:
    env = dict(os.environ)
    data_directory = root / "var"
    env.setdefault(
        "BI_CONTROL_DATABASE_URL",
        f"sqlite:///{(data_directory / 'control.db').as_posix()}",
    )
    env.setdefault("BI_DUCKDB_PATH", str(data_directory / "analytics.duckdb"))
    env.setdefault("BI_API_HOST", "127.0.0.1")
    env.setdefault("BI_API_PORT", "3102")
    env.setdefault("BI_WEB_PORT", "3101")
    env.setdefault("BI_REQUIRE_AUTH", "true")
    env.setdefault("BI_AUTH_SECRET", "bi-agent-local-development-secret")
    env.setdefault(
        "BI_WEB_ORIGINS",
        (
            f"http://127.0.0.1:{env['BI_WEB_PORT']},"
            f"http://localhost:{env['BI_WEB_PORT']}"
        ),
    )
    env.setdefault("BI_WORKER_POLL_SECONDS", "60")
    env.setdefault("WATCHPACK_POLLING", "true")
    env.setdefault("CHOKIDAR_USEPOLLING", "true")
    env.setdefault(
        "NEXT_PUBLIC_API_BASE_URL",
        f"http://127.0.0.1:{env['BI_API_PORT']}",
    )
    return env


def _worker_command(poll_seconds: str) -> list[str]:
    entrypoint = Path(sys.executable).with_name(
        "bi-agent-worker.exe" if os.name == "nt" else "bi-agent-worker"
    )
    if entrypoint.is_file():
        return [str(entrypoint), "--poll-seconds", poll_seconds]
    return [
        sys.executable,
        "-m",
        "bi_agent_worker.main",
        "--poll-seconds",
        poll_seconds,
    ]


def _web_binary(root: Path) -> str:
    web_directory = root / "apps" / "web"
    suffix = ".cmd" if os.name == "nt" else ""
    next_binary = web_directory / "node_modules" / ".bin" / f"next{suffix}"
    if next_binary.is_file():
        return str(next_binary)
    npm = shutil.which("npm")
    if npm is None:
        raise RuntimeError("npm is required to install and run the Web portal")
    print("Web dependencies are missing. Running npm install...")
    completed = subprocess.run(
        [npm, "install"],
        cwd=web_directory,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("npm install failed")
    if not next_binary.is_file():
        raise RuntimeError("Next.js was not installed by npm")
    return str(next_binary)


def _start_process(
    name: str,
    command: list[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
) -> subprocess.Popen[bytes]:
    print(f"Starting {name}...")
    try:
        return subprocess.Popen(
            command,
            cwd=cwd,
            env=dict(env),
            start_new_session=os.name != "nt",
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"Command for {name} was not found: {command[0]}") from exc


def _wait_until_ready(
    process: subprocess.Popen[bytes],
    url: str,
    *,
    timeout_seconds: float,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        exit_code = process.poll()
        if exit_code is not None:
            raise RuntimeError(
                f"Service exited before becoming ready with code {exit_code}"
            )
        try:
            with urlopen(url, timeout=1.0) as response:
                if response.status < 500:
                    return
        except (OSError, URLError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url}")


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name != "nt":
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        else:
            process.terminate()
        process.wait(timeout=10.0)
    except (OSError, subprocess.TimeoutExpired):
        if os.name != "nt":
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except OSError:
                pass
        else:
            process.kill()
        process.wait(timeout=5.0)
