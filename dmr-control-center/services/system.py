import asyncio
import os
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

try:
    import psutil
except Exception:  # pragma: no cover - dashboard still runs without metrics
    psutil = None

from .paths import CERTS_DIR, CONTROL_DIR, DMR_ENV, HBLINK_DIR, HYTERA_DIR, IPSC2HBP_DIR, LOG_DIR, SERVER_DIR


@dataclass(frozen=True)
class ManagedService:
    key: str
    label: str
    unit: str
    pid_file: Path
    process_hint: str


SERVICES = {
    "hblink": ManagedService("hblink", "HBLink", "hblink.service", LOG_DIR / "hblink.pid", "bridge.py"),
    "webptt": ManagedService("webptt", "WebPTT", "webptt.logical", LOG_DIR / "hblink.pid", "bridge.py"),
    "ipsc2hbp": ManagedService("ipsc2hbp", "IPSC2HBP", "ipsc2hbp.service", LOG_DIR / "ipsc2hbp.pid", "ipsc2hbp.py"),
    "hytera": ManagedService("hytera", "Hytera Homebrew Bridge", "hytera.service", LOG_DIR / "hytera.pid", "hytera-homebrew-bridge.py"),
}

ENV_DEFAULTS = {
    "WEBPTT_ENABLED": "1",
    "WEBPTT_INTERFACE": "0.0.0.0",
    "WEBPTT_PORT": "8080",
    "WEBPTT_HTTPS_PORT": "8443",
    "WEBPTT_TOKEN": "",
    "WEBPTT_CODEC_COMMAND": "/opt/ambe/pcm-to-ambe49",
    "WEBPTT_CODEC_OUTPUT": "ambe49",
    "WEBPTT_DECODE_COMMAND": "/opt/ambe/dmr72-to-pcm",
    "WEBPTT_RADIO_ID": "1234567",
    "WEBPTT_TX_SYSTEM": "MASTER-1",
    "WEBPTT_TX_SLOT": "1",
    "HBLINK_LOG_LEVEL": "INFO",
    "IPSC2HBP_LOG_LEVEL": "INFO",
    "DMR_LOGS_ENABLED": "1",
    "CONTROL_CENTER_ENABLED": "1",
    "CONTROL_CENTER_INTERFACE": "0.0.0.0",
    "CONTROL_CENTER_PORT": "8090",
}


def _run(args: list[str], timeout: int = 8) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=SERVER_DIR, text=True, capture_output=True, timeout=timeout)


def _systemctl(args: list[str]) -> subprocess.CompletedProcess:
    cmd = ["systemctl", *args]
    result = _run(cmd)
    if result.returncode == 0:
        return result
    sudo = _run(["sudo", "-n", "systemctl", *args])
    return sudo if sudo.returncode == 0 else result


def _load_env() -> dict[str, str]:
    env = dict(ENV_DEFAULTS)
    if DMR_ENV.exists():
        for line in DMR_ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def _save_env(updates: dict[str, str]) -> None:
    current = _load_env()
    current.update(updates)
    keys = list(ENV_DEFAULTS)
    extra = sorted(key for key in current if key not in ENV_DEFAULTS)
    lines = [f"{key}={current[key]}" for key in keys + extra if key in current]
    DMR_ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")


def log_recording_enabled() -> bool:
    return _load_env().get("DMR_LOGS_ENABLED") == "1"


def set_log_recording(enabled: bool) -> None:
    _save_env({"DMR_LOGS_ENABLED": "1" if enabled else "0"})


def webptt_enabled() -> bool:
    return _load_env().get("WEBPTT_ENABLED", "1") == "1"


def set_webptt_enabled(enabled: bool) -> None:
    _save_env({"WEBPTT_ENABLED": "1" if enabled else "0"})


def _shell_first_word(value: str) -> str:
    return (value or "").split(" ", 1)[0]


def _ensure_webptt_cert(env: dict[str, str]) -> None:
    https_port = env.get("WEBPTT_HTTPS_PORT", "")
    if not https_port:
        return
    CERTS_DIR.mkdir(parents=True, exist_ok=True)
    cert = CERTS_DIR / "webptt.crt"
    key = CERTS_DIR / "webptt.key"
    if cert.exists() and cert.stat().st_size > 0 and key.exists() and key.stat().st_size > 0:
        return
    host_ip = _run(["hostname", "-I"]).stdout.split()[0]
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-nodes",
            "-days", "3650", "-keyout", str(key), "-out", str(cert),
            "-subj", f"/CN={host_ip}",
            "-addext", f"subjectAltName=IP:{host_ip},IP:127.0.0.1,DNS:localhost",
        ],
        cwd=SERVER_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    try:
        key.chmod(0o600)
    except OSError:
        pass


def _pid_from_file(path: Path) -> int | None:
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except Exception:
        return None
    if psutil and psutil.pid_exists(pid):
        return pid
    return None


def _find_pid(hint: str) -> int | None:
    if not psutil:
        return None
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmdline = " ".join(proc.info.get("cmdline") or [])
        except (psutil.Error, TypeError):
            continue
        if hint in cmdline and str(SERVER_DIR) in cmdline:
            return int(proc.info["pid"])
    return None


def _service_pid(service: ManagedService) -> int | None:
    local_pid = _pid_from_file(service.pid_file) or _find_pid(service.process_hint)
    if local_pid:
        return local_pid
    result = _systemctl(["show", service.unit, "--property=MainPID", "--value"])
    try:
        pid = int(result.stdout.strip())
        if pid > 0 and (not psutil or psutil.pid_exists(pid)):
            return pid
    except Exception:
        pass
    return None


def _webptt_online(env: dict[str, str]) -> bool:
    if env.get("WEBPTT_ENABLED", "1") != "1":
        return False
    try:
        port = int(env.get("WEBPTT_PORT", "8080"))
    except ValueError:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


def _pids_for_service(service: ManagedService) -> list[int]:
    pids = []
    pid = _pid_from_file(service.pid_file)
    if pid:
        pids.append(pid)
    if psutil:
        for proc in psutil.process_iter(["pid", "cmdline"]):
            try:
                cmdline = " ".join(proc.info.get("cmdline") or [])
            except (psutil.Error, TypeError):
                continue
            if service.process_hint in cmdline and str(SERVER_DIR) in cmdline:
                proc_pid = int(proc.info["pid"])
                if proc_pid not in pids:
                    pids.append(proc_pid)
    return pids


def _terminate_service(service: ManagedService) -> tuple[bool, str]:
    pids = _pids_for_service(service)
    if not pids:
        try:
            service.pid_file.unlink(missing_ok=True)
        except OSError:
            pass
        return True, f"{service.label} ja estava parado."

    errors = []
    for pid in pids:
        try:
            if psutil:
                proc = psutil.Process(pid)
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except psutil.TimeoutExpired:
                    proc.kill()
            else:
                os.kill(pid, 15)
        except Exception as exc:
            errors.append(f"PID {pid}: {exc}")
    try:
        service.pid_file.unlink(missing_ok=True)
    except OSError:
        pass
    if errors:
        return False, "; ".join(errors)
    return True, f"{service.label} parado."


def _output_target(key: str, env: dict[str, str]):
    if env.get("DMR_LOGS_ENABLED") == "1":
        return (LOG_DIR / f"{key}.log").open("ab")
    return open(os.devnull, "ab")


def _service_command(key: str, env: dict[str, str]) -> tuple[Path, list[str]]:
    if key == "hblink":
        _ensure_webptt_cert(env)
        args = [
            str(HBLINK_DIR / "venv/bin/python3"),
            "bridge.py",
            "-c", "hblink.cfg",
            "-r", "rules.py",
            "-l", env["HBLINK_LOG_LEVEL"],
        ]
        if env.get("WEBPTT_ENABLED", "1") == "1":
            args.extend([
                "--webptt",
                "--webptt-interface", env["WEBPTT_INTERFACE"],
                "--webptt-port", env["WEBPTT_PORT"],
                "--webptt-tx-system", env["WEBPTT_TX_SYSTEM"],
                "--webptt-tx-slot", env["WEBPTT_TX_SLOT"],
            ])
            if env.get("WEBPTT_HTTPS_PORT"):
                args.extend([
                    "--webptt-https-port", env["WEBPTT_HTTPS_PORT"],
                    "--webptt-ssl-cert", str(CERTS_DIR / "webptt.crt"),
                    "--webptt-ssl-key", str(CERTS_DIR / "webptt.key"),
                ])
            if env.get("WEBPTT_TOKEN"):
                args.extend(["--webptt-token", env["WEBPTT_TOKEN"]])
            codec_command = env.get("WEBPTT_CODEC_COMMAND", "")
            if codec_command and env.get("WEBPTT_RADIO_ID") and os.access(_shell_first_word(codec_command), os.X_OK):
                args.extend([
                    "--webptt-codec-command", codec_command,
                    "--webptt-codec-output", env["WEBPTT_CODEC_OUTPUT"],
                    "--webptt-radio-id", env["WEBPTT_RADIO_ID"],
                ])
            decode_command = env.get("WEBPTT_DECODE_COMMAND", "")
            if decode_command and os.access(_shell_first_word(decode_command), os.X_OK):
                args.extend(["--webptt-decode-command", decode_command])
        return HBLINK_DIR, args
    if key == "ipsc2hbp":
        return IPSC2HBP_DIR, [
            str(IPSC2HBP_DIR / "venv/bin/python3"),
            "ipsc2hbp.py",
            "--log-level", env["IPSC2HBP_LOG_LEVEL"],
        ]
    if key == "hytera":
        return HYTERA_DIR, [
            str(HYTERA_DIR / "venv/bin/python3"),
            "bin/hytera-homebrew-bridge.py",
            "settings.ini",
        ]
    raise ValueError("Servico desconhecido.")


def _start_service(key: str) -> tuple[bool, str]:
    service = SERVICES[key]
    if _service_pid(service):
        return True, f"{service.label} ja esta rodando."
    env_values = _load_env()
    workdir, args = _service_command(key, env_values)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        output = _output_target(key, env_values)
        proc = subprocess.Popen(
            args,
            cwd=workdir,
            env={**os.environ, **env_values},
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        output.close()
    except Exception as exc:
        return False, f"Falha ao iniciar {service.label}: {exc}"
    service.pid_file.write_text(str(proc.pid), encoding="utf-8")
    time.sleep(0.7)
    if proc.poll() is not None:
        return False, f"{service.label} encerrou logo apos iniciar."
    return True, f"{service.label} iniciado."


def _ports_for_pid(pid: int | None) -> list[int]:
    if not psutil or not pid:
        return []
    ports = set()
    try:
        for conn in psutil.Process(pid).net_connections(kind="inet"):
            if conn.status == psutil.CONN_LISTEN and conn.laddr:
                ports.add(int(conn.laddr.port))
    except psutil.Error:
        return []
    return sorted(ports)


def _process_metrics(pid: int | None) -> dict:
    if not psutil or not pid:
        return {"cpu": 0.0, "ram": 0, "uptime": "-"}
    try:
        proc = psutil.Process(pid)
        uptime_seconds = max(0, int(time.time() - proc.create_time()))
        return {
            "cpu": round(proc.cpu_percent(interval=0.0), 1),
            "ram": proc.memory_info().rss,
            "uptime": format_uptime(uptime_seconds),
        }
    except psutil.Error:
        return {"cpu": 0.0, "ram": 0, "uptime": "-"}


def format_bytes(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def format_uptime(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def service_status(key: str) -> dict:
    service = SERVICES[key]
    if key == "webptt":
        env = _load_env()
        hblink_pid = _service_pid(SERVICES["hblink"])
        state = "ONLINE" if _webptt_online(env) else "OFFLINE"
        metrics = _process_metrics(hblink_pid if state == "ONLINE" else None)
        ports = []
        if state == "ONLINE":
            for value in (env.get("WEBPTT_PORT"), env.get("WEBPTT_HTTPS_PORT")):
                try:
                    if value:
                        ports.append(int(value))
                except ValueError:
                    pass
        return {
            "key": key,
            "label": service.label,
            "unit": "WebPTT dentro do HBLink",
            "state": state,
            "pid": hblink_pid if state == "ONLINE" else None,
            "ports": ports,
            **metrics,
            "ram_human": format_bytes(metrics["ram"]),
        }

    result = _systemctl(["is-active", service.unit])
    raw = result.stdout.strip()
    pid = _service_pid(service)
    if raw == "active" or pid:
        state = "ONLINE"
    elif raw == "activating":
        state = "STARTING"
    elif raw == "failed":
        state = "ERROR"
    else:
        state = "OFFLINE"
    metrics = _process_metrics(pid)
    ports = _ports_for_pid(pid)
    if key == "hblink":
        env = _load_env()
        webptt_ports = set()
        for value in (env.get("WEBPTT_PORT"), env.get("WEBPTT_HTTPS_PORT")):
            try:
                if value:
                    webptt_ports.add(int(value))
            except ValueError:
                pass
        ports = [port for port in ports if port not in webptt_ports]
    return {
        "key": key,
        "label": service.label,
        "unit": service.unit,
        "state": state,
        "pid": pid,
        "ports": ports,
        **metrics,
        "ram_human": format_bytes(metrics["ram"]),
    }


def all_status() -> list[dict]:
    return [service_status(key) for key in SERVICES]


def host_metrics() -> dict:
    if not psutil:
        return {"cpu": 0.0, "ram_percent": 0.0, "ram_used": "0 B", "ram_total": "0 B"}
    mem = psutil.virtual_memory()
    return {
        "cpu": psutil.cpu_percent(interval=0.0),
        "ram_percent": mem.percent,
        "ram_used": format_bytes(mem.used),
        "ram_total": format_bytes(mem.total),
    }


def service_action(key: str, action: str) -> tuple[bool, str]:
    if key not in SERVICES:
        return False, "Servico desconhecido."
    if action not in {"start", "stop", "restart"}:
        return False, "Acao invalida."

    if key == "webptt":
        if action == "stop":
            set_webptt_enabled(False)
            stopped, stop_msg = _terminate_service(SERVICES["hblink"])
            time.sleep(0.8)
            started, start_msg = _start_service("hblink")
            return started, f"WebPTT parado. {stop_msg} {start_msg}"
        set_webptt_enabled(True)
        stopped, stop_msg = _terminate_service(SERVICES["hblink"])
        time.sleep(0.8)
        started, start_msg = _start_service("hblink")
        return started, f"WebPTT iniciado. {stop_msg} {start_msg}"

    env_values = _load_env()
    if env_values.get("DMR_USE_SYSTEMD") == "1":
        service = SERVICES[key]
        result = _systemctl([action, service.unit])
        output = (result.stderr or result.stdout or "").strip()
        return result.returncode == 0, output or f"{service.label}: {action} solicitado."

    service = SERVICES[key]
    if action == "stop":
        return _terminate_service(service)
    if action == "start":
        return _start_service(key)

    stopped, stop_msg = _terminate_service(service)
    if not stopped:
        return False, stop_msg
    time.sleep(0.8)
    started, start_msg = _start_service(key)
    return started, f"{stop_msg} {start_msg}"


def all_action(action: str) -> list[tuple[str, bool, str]]:
    if action in {"start", "restart"}:
        set_webptt_enabled(True)
    keys = ["hblink", "ipsc2hbp", "hytera"]
    if action == "stop":
        keys = list(reversed(keys))
    results = []
    for key in keys:
        results.append((key, *service_action(key, action)))
        time.sleep(0.8)
    return results


async def status_stream():
    while True:
        yield {"services": all_status(), "host": host_metrics()}
        await asyncio.sleep(3)
