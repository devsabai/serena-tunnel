"""Install and supervise Serena and OpenAI's Windows tunnel client."""

from dataclasses import asdict, dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile

from windows_support import ProcessJob, read_legacy_runtime_key


TUNNELS_URL = "https://platform.openai.com/settings/organization/tunnels"
KEYS_URL = "https://platform.openai.com/settings/organization/api-keys"
PLUGINS_URL = "https://chatgpt.com/plugins"
API_HOST = "https://api.openai.com"
TUNNEL_ID = re.compile(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}\Z")
TERMINAL_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
EXCLUDED_ENV = {"CONTROL_PLANE_API_KEY", "OPENAI_API_KEY", "OPENAI_ADMIN_KEY",
                "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"}
TUNNEL_ENV_PREFIXES = ("CONTROL_PLANE_", "TUNNEL_CLIENT_", "MCP_", "HEALTH_",
                       "HARPOON_", "LOG_", "CLOUDFLARED_")
READ_TOOLS = ["initial_instructions", "list_dir", "find_file", "read_file",
              "search_for_pattern", "get_symbols_overview", "find_symbol",
              "find_referencing_symbols"]
EDIT_TOOLS = ["create_text_file", "replace_content", "replace_symbol_body",
              "insert_before_symbol", "insert_after_symbol", "rename_symbol"]


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    project: str = ""
    tunnel_id: str = ""
    allow_edits: bool = False

    def validate(self):
        if not self.project or not Path(self.project).is_dir():
            raise ValueError("Choose an existing project folder.")
        if not TUNNEL_ID.fullmatch(self.tunnel_id):
            raise ValueError("Enter the Tunnel ID shown in OpenAI Platform.")


def data_directory():
    override = os.environ.get("SERENA_TUNNEL_HOME")
    if override:
        return Path(override).resolve()
    launcher = Path(sys.executable if getattr(sys, "frozen", False) else __file__)
    return launcher.resolve().parent / "data"


def load_settings(home):
    try:
        data = json.loads((home / "settings.json").read_text(encoding="utf-8"))
        return Settings(str(data.get("project", "")), str(data.get("tunnel_id", "")),
                        data.get("allow_edits") is True)
    except (FileNotFoundError, ValueError, AttributeError):
        return Settings()


def save_settings(home, settings):
    temporary = home / "settings.json.tmp"
    temporary.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(home / "settings.json")


def runtime_key_path(home, tunnel_id):
    if not TUNNEL_ID.fullmatch(tunnel_id):
        raise ValueError("Enter a valid Tunnel ID to save or load its Runtime API Key.")
    return home / "runtime-keys" / f"{tunnel_id}.txt"


def save_runtime_key(home, tunnel_id, key):
    path = runtime_key_path(home, tunnel_id)
    key = key.strip()
    if not key or len(key.splitlines()) != 1 or "\x00" in key:
        raise ValueError("Enter the Runtime API Key on a single line.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(key + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def load_runtime_key(home, tunnel_id):
    path = runtime_key_path(home, tunnel_id)
    try:
        return path.read_text(encoding="utf-8-sig").strip() or None
    except FileNotFoundError:
        key = read_legacy_runtime_key(tunnel_id)
        if key:
            save_runtime_key(home, tunnel_id, key)
        return key


def child_env():
    return {name: value for name, value in os.environ.items() if name.upper() not in EXCLUDED_ENV}


def tunnel_environment(key):
    env = {name: value for name, value in child_env().items()
           if not name.upper().startswith(TUNNEL_ENV_PREFIXES)}
    env["CONTROL_PLANE_API_KEY"] = key
    return env


def check_cancelled(cancel):
    if cancel.is_set():
        raise Cancelled


def download_executable(repository, asset_name, executable, destination, log, cancel):
    request = Request(f"https://api.github.com/repos/{repository}/releases/latest",
                      headers={"User-Agent": "SerenaTunnel-Windows", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=25) as response:
        release = json.load(response)
    name = asset_name(release["tag_name"])
    asset = next((item for item in release["assets"] if item["name"] == name), None)
    if not asset:
        raise RuntimeError(f"GitHub Releases did not contain {name}.")
    expected = asset.get("digest") or ""
    url = asset["browser_download_url"]
    prefix = f"https://github.com/{repository}/releases/download/"
    if not url.startswith(prefix) or not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
        raise RuntimeError(f"Could not verify the download source or SHA-256 for {name}.")
    log(f"Downloading {name}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        archive = Path(folder) / "download.zip"
        digest = hashlib.sha256()
        check_cancelled(cancel)
        with urlopen(url, timeout=25) as response, archive.open("wb") as out:
            while block := response.read(256 * 1024):
                check_cancelled(cancel)
                digest.update(block)
                out.write(block)
        if f"sha256:{digest.hexdigest()}" != expected:
            raise RuntimeError(f"The SHA-256 of {name} does not match the GitHub release.")
        output = Path(folder) / executable
        with zipfile.ZipFile(archive) as bundle:
            files = [item for item in bundle.infolist()
                     if not item.is_dir() and PurePosixPath(item.filename).name == executable]
            if len(files) != 1:
                raise RuntimeError(f"Expected exactly one {executable} in {name}.")
            with bundle.open(files[0]) as source, output.open("wb") as out:
                shutil.copyfileobj(source, out)
        check_cancelled(cancel)
        output.replace(destination)


def start_process(job, arguments, cwd, env, label, log, secret=""):
    process = subprocess.Popen(
        [str(arg) for arg in arguments], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        job.open_process(process.pid)
    except OSError:
        if process.poll() is None:
            process.kill()
            process.wait()
            process.stdout.close()
            raise

    def read_output():
        with process.stdout:
            for line in iter(process.stdout.readline, ""):
                line = TERMINAL_ESCAPE.sub("", line.rstrip("\r\n"))
                if secret:
                    line = line.replace(secret, "[redacted]")
                log(line, label)

    reader = Thread(target=read_output, daemon=True)
    reader.start()
    return process, reader


def wait_process(process, cancel, timeout):
    deadline = time.monotonic() + timeout
    while process.poll() is None:
        if cancel.wait(0.1):
            raise Cancelled
        if time.monotonic() >= deadline:
            raise TimeoutError("The process did not respond before the timeout.")
    return process.returncode


def close_processes(job, processes):
    job.close()
    for process, reader in processes:
        process.wait(timeout=5)
        reader.join(timeout=2)


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def ready_port(file):
    parsed = urlsplit(file.read_text(encoding="utf-8").strip())
    if (parsed.scheme, parsed.hostname, parsed.path) not in (
        ("http", "127.0.0.1", ""), ("http", "127.0.0.1", "/"),
    ) or not parsed.port or parsed.username or parsed.query or parsed.fragment:
        raise ValueError("Invalid local health URL")
    return parsed.port


def tunnel_ready(file):
    try:
        connection = http.client.HTTPConnection("127.0.0.1", ready_port(file), timeout=1)
        try:
            connection.request("GET", "/readyz")
            return connection.getresponse().status == 200
        finally:
            connection.close()
    except (OSError, ValueError, http.client.HTTPException):
        return False


def serena_ready(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "Serena Tunnel", "version": "1"},
    }}
    try:
        connection.request("POST", "/mcp", json.dumps(message), {
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        })
        response = connection.getresponse()
        if response.status != 200:
            return False
        session = response.getheader("Mcp-Session-Id")
        if "text/event-stream" in response.getheader("Content-Type", ""):
            for _ in range(8):
                line = response.readline(64 * 1024)
                if line.startswith(b"data:") or not line:
                    break
            result = json.loads(line.removeprefix(b"data:"))
        else:
            result = json.loads(response.read(64 * 1024))
        if session:
            connection.close()
            connection.request("DELETE", "/mcp", headers={"Mcp-Session-Id": session})
            connection.getresponse().close()
        return "serena" in result.get("result", {}).get("serverInfo", {}).get("name", "").lower()
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


class Bridge:
    def __init__(self, home, log, status):
        self.home = home
        self.bin = home / "bin"
        self.tunnel = self.bin / "tunnel-client.exe"
        self.serena = self.bin / "serena.exe"
        self.installed_at = self.home / "installed-at.txt"
        self.log = log
        self.status = status

    def installed(self):
        return (self.serena.is_file() and self.tunnel.is_file() and self.installed_at.is_file()
                and self.installed_at.read_text(encoding="utf-8") == str(self.home))

    def install(self, cancel):
        self.bin.mkdir(parents=True, exist_ok=True)
        machine = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE")
        architecture = {"AMD64": "amd64", "ARM64": "arm64"}.get(machine)
        if not architecture:
            raise RuntimeError("This application requires Windows on x64 or ARM64.")
        uv = self.bin / "uv.exe"
        uv_on_path = shutil.which("uv.exe")
        if not uv.is_file() and uv_on_path:
            uv = Path(uv_on_path)
        if not uv.is_file():
            target = "aarch64" if architecture == "arm64" else "x86_64"
            download_executable("astral-sh/uv", lambda _: f"uv-{target}-pc-windows-msvc.zip",
                                "uv.exe", uv, self.log, cancel)
        if not self.tunnel.is_file():
            download_executable("openai/tunnel-client", lambda tag: f"tunnel-client-{tag}-windows-{architecture}.zip",
                                "tunnel-client.exe", self.tunnel, self.log, cancel)
        env = {name: value for name, value in child_env().items() if not name.upper().startswith("UV_")}
        env.update(UV_TOOL_DIR=str(self.home / "uv-tools"), UV_TOOL_BIN_DIR=str(self.bin),
                   UV_CACHE_DIR=str(self.home / "uv-cache"), UV_PYTHON_INSTALL_DIR=str(self.home / "uv-python"),
                   UV_PYTHON_INSTALL_REGISTRY="0", UV_NO_PROGRESS="1")
        self.log("Installing Serena with uv")
        with ProcessJob() as job:
            check_cancelled(cancel)
            args = [uv, "--no-config", "tool", "install", "--force", "--managed-python", "--python", "3.13", "serena-agent"]
            child = start_process(job, args, self.home, env, "uv", self.log)
            try:
                if wait_process(child[0], cancel, 900):
                    raise RuntimeError("uv could not install Serena. See the Activity Log for details.")
            finally:
                close_processes(job, [child])
        if not self.serena.is_file() or not self.tunnel.is_file():
            raise RuntimeError("Serena or tunnel-client is missing after installation.")
        self.installed_at.write_text(str(self.home), encoding="utf-8")

    def connect(self, settings, key, cancel, check_only=False):
        settings.validate()
        if not self.installed():
            raise RuntimeError("Install Serena and tunnel-client before connecting.")
        settings_project = Path(settings.project).resolve()
        with tempfile.TemporaryDirectory(dir=self.home, prefix="session-") as session, ProcessJob() as job:
            session = Path(session)
            context = session / "context.yml"
            tools = READ_TOOLS + (EDIT_TOOLS if settings.allow_edits else [])
            context.write_text(json.dumps({"description": "Serena for the selected project",
                                           "fixed_tools": tools}), encoding="utf-8")
            children = []
            try:
                check_cancelled(cancel)
                port = available_port()
                env = child_env()
                env.update(SERENA_HOME=str(self.home / "serena-data"), PYTHONUTF8="1",
                           PYTHONUNBUFFERED="1")
                serena_args = [self.serena, "start-mcp-server", "--transport", "streamable-http",
                               "--host", "127.0.0.1", "--port", str(port), "--project", settings_project,
                               "--context", context, "--agent-interface", "tools", "--enable-web-dashboard", "false",
                               "--enable-gui-log-window", "false", "--open-web-dashboard", "false"]
                serena = start_process(job, serena_args, self.home, env, "Serena", self.log)
                children.append(serena)
                self.wait_for_serena(serena[0], port, cancel)
                self.log("Serena MCP is responding locally.")
                options = ["--control-plane.base-url", API_HOST, "--control-plane.tunnel-id", settings.tunnel_id,
                           "--mcp.server-url", f"http://127.0.0.1:{port}/mcp", "--mcp.oauth-discovery", "disabled"]
                env = tunnel_environment(key)
                if check_only:
                    self.status("Running Tunnel diagnostics...")
                    doctor = start_process(job, [self.tunnel, "doctor", "--explain", *options],
                                           session, env, "doctor", self.log, key)
                    children.append(doctor)
                    if wait_process(doctor[0], cancel, 120):
                        raise RuntimeError("Tunnel diagnostics failed. See the Tunnel tab for details.")
                    return
                health = session / "health.url"
                client = start_process(job, [self.tunnel, "run", *options, "--health.listen-addr", "127.0.0.1:0",
                                              "--health.url-file", health], session, env, "Tunnel", self.log, key)
                children.append(client)
                self.watch_connection(serena[0], client[0], health, cancel)
            finally:
                close_processes(job, children)

    def wait_for_serena(self, process, port, cancel):
        self.status("Starting Serena MCP...")
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            check_cancelled(cancel)
            if process.poll() is not None:
                raise RuntimeError(f"Serena exited with code {process.returncode}.")
            if serena_ready(port):
                return
            cancel.wait(0.4)
        raise TimeoutError("Serena MCP did not respond before the timeout.")

    def watch_connection(self, serena, tunnel, health, cancel):
        previous = None
        while not cancel.is_set():
            for label, process in (("Serena", serena), ("Tunnel", tunnel)):
                if process.poll() is not None:
                    raise RuntimeError(f"{label} exited with code {process.returncode}.")
            ready = tunnel_ready(health)
            if ready != previous:
                self.status("Tunnel is ready for ChatGPT" if ready else "Waiting for Tunnel to connect...")
                previous = ready
            cancel.wait(1)
