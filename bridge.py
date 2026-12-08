"""Install and supervise Serena and OpenAI's Windows tunnel client."""

from collections import deque
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
import hashlib
import http.client
from importlib.metadata import distributions
import json
import os
from pathlib import Path, PurePosixPath
from queue import Empty
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
from urllib.parse import urlsplit
from urllib.error import URLError
from urllib.request import Request, urlopen
import zipfile

from windows_support import ProcessJob, read_legacy_runtime_key


TUNNELS_URL = "https://platform.openai.com/settings/organization/tunnels"
KEYS_URL = "https://platform.openai.com/settings/organization/api-keys"
PLUGINS_URL = "https://chatgpt.com/plugins"
API_HOST = "https://api.openai.com"
PYPI_INDEX = "https://pypi.org/simple"
SERENA_RELEASE_API = "https://pypi.org/pypi/serena-agent/json"
TUNNEL_ID = re.compile(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}\Z")
TERMINAL_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
EXCLUDED_ENV = {"CONTROL_PLANE_API_KEY", "OPENAI_API_KEY", "OPENAI_ADMIN_KEY",
                "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "__PYVENV_LAUNCHER__"}
DASHBOARD_URL = re.compile(r"PORTABLE_SERENA_DASHBOARD=(http://127\.0\.0\.1:(\d{1,5})/dashboard/index\.html)\Z")
TUNNEL_ENV_PREFIXES = ("CONTROL_PLANE_", "TUNNEL_CLIENT_", "MCP_", "HEALTH_",
                       "HARPOON_", "LOG_", "CLOUDFLARED_")
READ_TOOLS = ["initial_instructions", "get_current_config", "list_dir", "find_file", "read_file",
              "search_for_pattern", "get_symbols_overview", "find_symbol",
              "find_referencing_symbols"]
EDIT_TOOLS = ["create_text_file", "replace_content", "replace_symbol_body",
              "insert_before_symbol", "insert_after_symbol", "rename_symbol"]
SERENA_BOOTSTRAP = """\
import site
import sys
from importlib.metadata import distribution

site.addsitedir(sys.argv.pop(1))
sys.argv[0] = 'serena'
if sys.argv[1:2] == ['--portable-project']:
    import json
    from pathlib import Path
    from tempfile import NamedTemporaryFile
    from ruamel.yaml import YAML
    from serena.config.serena_config import ProjectConfig, SerenaConfig
    from solidlsp.ls_config import LanguageServerRegistry

    profile = json.loads(sys.argv.pop(2))
    del sys.argv[1]
    registry = LanguageServerRegistry.get_instance()
    try:
        servers = [registry.resolve(server) for server in profile['language_servers']]
    except ValueError as exc:
        sys.exit(str(exc))
    root = Path(profile['path'])
    config = SerenaConfig.from_config_file()
    project_file = Path(config.get_project_yml_location(root))
    if not project_file.is_file():
        ProjectConfig.autogenerate(root, config, project_name=profile['name'], languages=servers)
    local = project_file.with_name('project.local.yml')
    yaml = YAML()
    if local.is_symlink():
        sys.exit('The Serena project.local.yml is a symbolic link. Edit its language servers directly.')
    if local.is_file():
        with local.open(encoding='utf-8-sig') as stream:
            overrides = yaml.load(stream)
    else:
        overrides = None
    if overrides is None:
        overrides = {'language_servers': []}
    if not isinstance(overrides, dict):
        sys.exit('The Serena project.local.yml must contain a mapping of settings.')
    ids = [server.get_key() for server in servers]
    if overrides.get('language_servers') != ids or 'languages' in overrides or 'language' in overrides:
        overrides.pop('languages', None)
        overrides.pop('language', None)
        overrides['language_servers'] = ids
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=local.parent, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            try:
                yaml.dump(overrides, stream)
            except Exception:
                stream.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(local)
        finally:
            temporary.unlink(missing_ok=True)
    print('Language servers for this project: ' + ', '.join(ids), flush=True)
entry = distribution('serena-agent').entry_points.select(group='console_scripts', name='serena')
cli = next(iter(entry)).load()
if sys.argv[1:2] == ['start-mcp-server']:
    from click import Context
    from serena.mcp import SerenaMCPFactory

    # Keep the dashboard local and embedded; never change the saved global config.
    # Use the agent created by this MCP factory, not a scan of dashboard ports.
    create_agent = getattr(SerenaMCPFactory, '_create_serena_agent', None)
    if callable(create_agent):
        def portable_agent(self, serena_config, *args, **kwargs):
            fields = ('web_dashboard_listen_address', 'web_dashboard_trusted_hosts',
                      'web_dashboard_interface', 'web_dashboard_open_on_launch')
            if all(hasattr(serena_config, field) for field in fields):
                serena_config.web_dashboard_listen_address = '127.0.0.1'
                serena_config.web_dashboard_trusted_hosts = ['127.0.0.1', 'localhost']
                serena_config.web_dashboard_interface = 'browser'
                serena_config.web_dashboard_open_on_launch = False
            else:
                serena_config.web_dashboard = False
                print('Serena dashboard integration is not supported by this configuration.', flush=True)
            agent = create_agent(self, serena_config, *args, **kwargs)
            get_url = getattr(agent, 'get_dashboard_url', None)
            if callable(get_url):
                try:
                    url = get_url()
                    if url:
                        print('PORTABLE_SERENA_DASHBOARD=' + url, flush=True)
                except Exception:
                    print('Could not obtain the Serena dashboard URL.', flush=True)
            return agent
        SerenaMCPFactory._create_serena_agent = portable_agent
    else:
        # Unknown upstream factory: fail closed for the optional dashboard.
        index = sys.argv.index('--enable-web-dashboard')
        sys.argv[index + 1] = 'false'
        print('Serena dashboard integration is not supported by this version.', flush=True)

    command = cli.get_command(Context(cli), 'start-mcp-server')
    # Serena 1.x already uses the tools interface and does not accept the switch.
    if command is not None and any('--agent-interface' in getattr(param, 'opts', ()) for param in command.params):
        sys.argv[2:2] = ['--agent-interface', 'tools']
sys.exit(cli())
"""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    project: str = ""
    tunnel_id: str = ""
    allow_edits: bool = False
    project_profile: str = ""

    def validate(self):
        if not self.project or not Path(self.project).is_dir():
            raise ValueError("Choose an existing project folder.")
        if not TUNNEL_ID.fullmatch(self.tunnel_id):
            raise ValueError("Enter the Tunnel ID shown in OpenAI Platform.")


def data_directory():
    frozen = getattr(sys, "frozen", False)
    override = os.environ.get("SERENA_TUNNEL_HOME") if not frozen else None
    if override:
        return Path(override).resolve()
    launcher = Path(sys.executable if frozen else __file__)
    return launcher.resolve().parent / "data"


def load_settings(home):
    try:
        data = json.loads((home / "settings.json").read_text(encoding="utf-8"))
        return Settings(str(data.get("project", "")), str(data.get("tunnel_id", "")),
                        data.get("allow_edits") is True, str(data.get("project_profile") or ""))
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


def portable_environment(home, python=None):
    env = {name.upper(): value for name, value in os.environ.items()
           if name.upper() not in EXCLUDED_ENV and not name.upper().startswith(("UV_", "PYTHON", "PIP_"))}
    windows = Path(env["SYSTEMROOT"])
    system32 = windows / "System32"
    paths = [home / "bin", system32, windows, system32 / "WindowsPowerShell" / "v1.0"]
    if python is not None:
        paths.insert(0, python.parent)
    temporary = home / "tmp"
    profile = home / "profile"
    roaming = profile / "AppData" / "Roaming"
    local = profile / "AppData" / "Local"
    for directory in (temporary, roaming, local):
        directory.mkdir(parents=True, exist_ok=True)
    env.update(
        PATH=os.pathsep.join(map(str, paths)), COMSPEC=str(system32 / "cmd.exe"),
        TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary),
        USERPROFILE=str(profile), APPDATA=str(roaming), LOCALAPPDATA=str(local),
        XDG_CACHE_HOME=str(home / "cache"), XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "share"), XDG_STATE_HOME=str(home / "state"),
        SERENA_HOME=str(home / "serena-data"), PYTHONNOUSERSITE="1",
        UV_CACHE_DIR=str(home / "uv-cache"), UV_TOOL_DIR=str(home / "uv-tools"),
        UV_TOOL_BIN_DIR=str(home / "bin"), UV_PYTHON_INSTALL_DIR=str(home / "uv-python"),
        UV_PYTHON_BIN_DIR=str(home / "bin"), UV_PYTHON_INSTALL_REGISTRY="0",
        UV_PYTHON_NO_REGISTRY="1", UV_PYTHON_INSTALL_BIN="0", UV_NO_PROGRESS="1",
    )
    return env


def tunnel_environment(home, key):
    env = {name: value for name, value in portable_environment(home).items()
           if not name.startswith(TUNNEL_ENV_PREFIXES)}
    env["CONTROL_PLANE_API_KEY"] = key
    return env


def check_cancelled(cancel):
    if cancel.is_set():
        raise Cancelled


@dataclass(frozen=True)
class ReleaseAsset:
    tag: str
    name: str
    url: str
    digest: str


def release_metadata(url, accept="application/json"):
    request = Request(url, headers={"User-Agent": "SerenaTunnel-Windows", "Accept": accept})
    try:
        with urlopen(request, timeout=25) as response:
            return json.load(response)
    except (URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"Could not check releases at {urlsplit(url).hostname}: {exc}") from exc


def latest_serena_version():
    version = release_metadata(SERENA_RELEASE_API)["info"]["version"]
    if not re.fullmatch(r"[0-9][A-Za-z0-9.+!_-]*", version):
        raise RuntimeError("PyPI did not report a valid Serena version.")
    return version


def installed_serena_version(folder):
    packages = list(distributions(name="serena-agent", path=[str(folder)]))
    return packages[0].version if len(packages) == 1 else None


def latest_release_asset(repository, asset_name):
    release = release_metadata(f"https://api.github.com/repos/{repository}/releases/latest",
                               "application/vnd.github+json")
    tag = release["tag_name"]
    name = asset_name(tag)
    asset = next((item for item in release["assets"] if item["name"] == name), None)
    if not asset:
        raise RuntimeError(f"GitHub Releases did not contain {name}.")
    expected = asset.get("digest") or ""
    url = asset["browser_download_url"]
    prefix = f"https://github.com/{repository}/releases/download/"
    if not url.startswith(prefix) or not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
        raise RuntimeError(f"Could not verify the download source or SHA-256 for {name}.")
    return ReleaseAsset(tag, name, url, expected)


def download_executable(release, executable, destination, log, cancel):
    log(f"Downloading {release.name}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        archive = Path(folder) / "download.zip"
        digest = hashlib.sha256()
        check_cancelled(cancel)
        with urlopen(release.url, timeout=25) as response, archive.open("wb") as out:
            while block := response.read(256 * 1024):
                check_cancelled(cancel)
                digest.update(block)
                out.write(block)
        if f"sha256:{digest.hexdigest()}" != release.digest:
            raise RuntimeError(f"The SHA-256 of {release.name} does not match the GitHub release.")
        output = Path(folder) / executable
        with zipfile.ZipFile(archive) as bundle:
            files = [item for item in bundle.infolist()
                     if not item.is_dir() and PurePosixPath(item.filename).name == executable]
            if len(files) != 1:
                raise RuntimeError(f"Expected exactly one {executable} in {release.name}.")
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


def mcp_result(response):
    if "text/event-stream" in response.getheader("Content-Type", ""):
        for _ in range(12):
            line = response.readline(64 * 1024)
            if line.startswith(b"data:"):
                return json.loads(line[5:])["result"]
            if not line:
                break
        raise ValueError("The MCP response did not contain a result.")
    return json.loads(response.read(64 * 1024))["result"]


def reported_language_servers(text):
    match = re.search(r"^[ \t]*Active language servers:[ \t]*([^\r\n]*)", text, re.MULTILINE | re.IGNORECASE)
    if match is None:
        return None
    value = match[1].strip().rstrip(".")
    if not value or value == "[]":
        return ()
    names = tuple(name.strip() for name in value.split(","))
    return names if all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in names) else None


def read_language_servers(connection, headers, session, server):
    names = reported_language_servers(str(server.get("instructions", "")))
    if names is not None:
        return names
    connection.close()
    if session:
        headers["Mcp-Session-Id"] = session
    if protocol := server.get("protocolVersion"):
        headers["MCP-Protocol-Version"] = protocol
    try:
        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        connection.request("POST", "/mcp", json.dumps(notification), headers)
        response = connection.getresponse()
        if response.status != 202:
            return None
        response.close()
        connection.close()
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "initial_instructions", "arguments": {}}}
        connection.request("POST", "/mcp", json.dumps(call), headers)
        response = connection.getresponse()
        if response.status == 200:
            result = mcp_result(response)
            if not result.get("isError"):
                text = "\n".join(part.get("text", "") for part in result.get("content", []) if part.get("type") == "text")
                return reported_language_servers(text)
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        pass
    return None


def serena_ready(port, on_language_servers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "Serena Tunnel", "version": "1"},
    }}
    session = None
    try:
        connection.request("POST", "/mcp", json.dumps(message), headers)
        response = connection.getresponse()
        if response.status != 200:
            return False
        session = response.getheader("Mcp-Session-Id")
        server = mcp_result(response)
        name = server.get("serverInfo", {}).get("name", "").lower()
        # Serena 1.x used the MCP SDK's default server name.
        ready = "serena" in name or (name == "fastmcp" and "serena" in str(server.get("instructions", "")).lower())
        if ready and on_language_servers is not None:
            on_language_servers(read_language_servers(connection, headers, session, server))
        return ready
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        return False
    finally:
        connection.close()
        if session:
            try:
                connection.request("DELETE", "/mcp", headers={"Mcp-Session-Id": session})
                connection.getresponse().close()
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()


class Bridge:
    def __init__(self, home, log, status, on_language_servers=None, on_dashboard=None):
        self.home = home.resolve()
        self.bin = self.home / "bin"
        self.uv = self.bin / "uv.exe"
        self.tunnel = self.bin / "tunnel-client.exe"
        self.python_dir = self.home / "uv-python"
        self.packages = self.home / "serena-packages"
        self.runtime = self.home / "runtime.json"
        self.log = log
        self.status = status
        self.on_language_servers = on_language_servers
        self.on_dashboard = on_dashboard

    def installed(self):
        return self.python_executable() is not None

    def runtime_metadata(self):
        try:
            metadata = json.loads(self.runtime.read_text(encoding="utf-8"))
            return metadata if isinstance(metadata, dict) else {}
        except (OSError, ValueError):
            return {}

    def managed_python(self, metadata):
        try:
            relative = Path(metadata["python"])
            if relative.anchor:
                return None
            return self.local_python(self.home / relative)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            return None

    def python_executable(self):
        files = (self.uv, self.tunnel, self.packages / "serena" / "cli.py")
        if all(path.is_file() and path.resolve().is_relative_to(self.home) for path in files):
            return self.managed_python(self.runtime_metadata())
        return None

    def local_python(self, path):
        python = path.resolve()
        python_dir = self.python_dir.resolve()
        if (python.name.lower() != "python.exe" or not python.is_file()
                or not python.is_relative_to(python_dir) or not python_dir.is_relative_to(self.home)):
            raise ValueError("uv did not return a Python executable inside the app folder.")
        return python

    def prepare(self, cancel):
        check_cancelled(cancel)
        self.bin.mkdir(parents=True, exist_ok=True)
        machine = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE")
        architecture = {"AMD64": "amd64", "ARM64": "arm64"}.get(machine)
        if not architecture:
            raise RuntimeError("This application requires Windows on x64 or ARM64.")
        for folder in (self.bin, self.python_dir, self.packages):
            if not folder.resolve().is_relative_to(self.home):
                raise RuntimeError("The runtime must stay inside the app folder.")
        for executable in (self.uv, self.tunnel):
            if not executable.resolve().is_relative_to(self.bin):
                raise RuntimeError("Portable executables must stay inside the app's bin folder.")
        self.status("Checking for the latest Serena and tunnel-client releases...")
        serena_version = latest_serena_version()
        check_cancelled(cancel)
        tunnel_release = latest_release_asset("openai/tunnel-client",
                                              lambda tag: f"tunnel-client-{tag}-windows-{architecture}.zip")
        check_cancelled(cancel)
        if not self.uv.is_file():
            target = "aarch64" if architecture == "arm64" else "x86_64"
            uv_release = latest_release_asset("astral-sh/uv", lambda _: f"uv-{target}-pc-windows-msvc.zip")
            download_executable(uv_release, "uv.exe", self.uv, self.log, cancel)

        metadata = self.runtime_metadata()
        python = self.managed_python(metadata)
        python_was_missing = python is None
        if python_was_missing:
            python = self.prepare_python(cancel)
        if (python_was_missing or not (self.packages / "serena" / "cli.py").is_file()
                or installed_serena_version(self.packages) != serena_version):
            self.prepare_serena(python, serena_version, cancel)
        if not self.tunnel.is_file() or metadata.get("tunnel_digest") != tunnel_release.digest:
            self.status(f"Preparing portable tunnel-client {tunnel_release.tag}...")
            download_executable(tunnel_release, "tunnel-client.exe", self.tunnel, self.log, cancel)
        check_cancelled(cancel)
        runtime = {"python": python.relative_to(self.home).as_posix(),
                   "tunnel_digest": tunnel_release.digest}
        if metadata != runtime:
            temporary = self.runtime.with_suffix(".tmp")
            temporary.write_text(json.dumps(runtime), encoding="utf-8")
            temporary.replace(self.runtime)
        self.log(f"Serena {serena_version} and tunnel-client {tunnel_release.tag} are ready.")

    def prepare_python(self, cancel):
        env = portable_environment(self.home)
        uv = [self.uv, "--no-config"]
        self.status("Preparing portable Python 3.13...")
        self.log("Preparing Python 3.13 inside the app folder")
        args = [*uv, "python", "install", "3.13", "--no-bin", "--no-registry"]
        self.run_setup(args, env, cancel, "uv could not prepare portable Python.")
        args = [*uv, "python", "find", "3.13", "--managed-python", "--no-python-downloads"]
        result = self.run_setup(args, env, cancel, "uv could not find the portable Python executable.")
        if not result:
            raise RuntimeError("uv did not report the portable Python executable.")
        return self.local_python(Path(result.strip()))

    def prepare_serena(self, python, version, cancel):
        self.status(f"Preparing portable Serena {version}...")
        self.log(f"Preparing Serena {version} packages inside the app folder")
        env = portable_environment(self.home, python)
        with tempfile.TemporaryDirectory(dir=self.home / "tmp", prefix="packages-") as folder:
            staged_packages = Path(folder) / "serena-packages"
            args = [self.uv, "--no-config", "pip", "install", "--python", python, "--target", staged_packages,
                    "--default-index", PYPI_INDEX, "--link-mode", "copy",
                    f"serena-agent=={version}"]
            self.run_setup(args, env, cancel, f"uv could not prepare the latest Serena ({version}).")
            if (not (staged_packages / "serena" / "cli.py").is_file()
                    or installed_serena_version(staged_packages) != version):
                raise RuntimeError(f"Serena {version} was not found after setup.")
            check_cancelled(cancel)
            previous = Path(folder) / "previous-packages"
            if self.packages.exists():
                self.packages.rename(previous)
            try:
                staged_packages.rename(self.packages)
            except OSError:
                if previous.exists():
                    previous.rename(self.packages)
                raise

    def run_setup(self, args, env, cancel, error):
        check_cancelled(cancel)
        output = deque(maxlen=1)

        def log(line, source):
            if line.strip():
                output.append(line)
            self.log(line, source)

        with ProcessJob() as job:
            child = start_process(job, args, self.home, env, "uv", log)
            try:
                if wait_process(child[0], cancel, 900):
                    raise RuntimeError(error + " See the Activity Log for details.")
            finally:
                close_processes(job, [child])
        return output[0] if output else None

    def connect(self, settings, key, cancel, check_only=False, profile=None, restart=None, on_restart_ready=None):
        settings.validate()
        self.prepare(cancel)
        python = self.python_executable()
        if python is None:
            raise RuntimeError("Install Serena and tunnel-client before connecting.")
        with (tempfile.TemporaryDirectory(dir=self.home, prefix="session-") as session,
              ProcessJob() as tunnel_job, ExitStack() as serena_session):
            session = Path(session)
            port = available_port()
            tunnel_children = []
            try:
                serena = serena_session.enter_context(self.start_serena(python, settings, profile, session, port, cancel))
                check_cancelled(cancel)
                options = ["--control-plane.base-url", API_HOST, "--control-plane.tunnel-id", settings.tunnel_id,
                           "--mcp.server-url", f"http://127.0.0.1:{port}/mcp", "--mcp.oauth-discovery", "disabled"]
                env = tunnel_environment(self.home, key)
                if check_only:
                    self.status("Running Tunnel diagnostics...")
                    doctor = start_process(tunnel_job, [self.tunnel, "doctor", "--explain", *options],
                                           session, env, "doctor", self.log, key)
                    tunnel_children.append(doctor)
                    if wait_process(doctor[0], cancel, 120):
                        raise RuntimeError("Tunnel diagnostics failed. See the Tunnel tab for details.")
                    return
                health = session / "health.url"
                client = start_process(tunnel_job, [self.tunnel, "run", *options, "--health.listen-addr", "127.0.0.1:0",
                                              "--health.url-file", health], session, env, "Tunnel", self.log, key)
                tunnel_children.append(client)
                while not cancel.is_set():
                    if on_restart_ready:
                        on_restart_ready(settings.project_profile or Path(settings.project).name)
                    request = self.watch_connection(serena, client[0], health, cancel, restart)
                    if request is None:
                        break
                    settings, profile = request
                    self.status("Restarting Serena...")
                    serena_session.close()
                    serena = serena_session.enter_context(self.start_serena(python, settings, profile, session, port, cancel))
            finally:
                close_processes(tunnel_job, tunnel_children)

    @contextmanager
    def start_serena(self, python, settings, profile, session, port, cancel):
        check_cancelled(cancel)
        context = session / "context.yml"
        tools = READ_TOOLS + (EDIT_TOOLS if settings.allow_edits else [])
        context.write_text(json.dumps({
            "description": "Serena for the selected project",
            "prompt": "Use the available Serena tools to work with the selected project.",
            "fixed_tools": tools,
        }), encoding="utf-8")
        arguments = [python, "-I", "-S", "-B", "-u", "-X", "utf8", "-c", SERENA_BOOTSTRAP, self.packages]
        if profile and profile.language_servers:
            arguments.extend(["--portable-project", json.dumps(asdict(profile))])
        arguments.extend(["start-mcp-server", "--transport", "streamable-http", "--host", "127.0.0.1", "--port", str(port),
                          "--project", Path(settings.project).resolve(), "--context", context, "--enable-web-dashboard", "true",
                          "--enable-gui-log-window", "false", "--open-web-dashboard", "false"])
        dashboard = []
        dashboard_reported = Event()

        def capture_output(line, source="Serena"):
            match = DASHBOARD_URL.fullmatch(line)
            if match and 0 < int(match[2]) <= 65535:
                dashboard[:] = [match[1]]
                dashboard_reported.set()
            else:
                self.log(line, source)

        if self.on_dashboard:
            self.on_dashboard("")
        with ProcessJob() as job:
            serena = start_process(job, arguments, self.home, portable_environment(self.home, python), "Serena", capture_output)
            try:
                self.wait_for_serena(serena[0], port, cancel)
                self.log("Serena MCP is responding locally.")
                if self.on_dashboard:
                    # The child prints the URL before the MCP server starts; allow its
                    # output reader to catch up after the MCP readiness check.
                    dashboard_reported.wait(1)
                    if dashboard and not cancel.is_set():
                        self.on_dashboard(dashboard[0])
                yield serena[0]
            finally:
                if self.on_dashboard:
                    self.on_dashboard("")
                close_processes(job, [serena])

    def wait_for_serena(self, process, port, cancel):
        self.status("Starting Serena MCP...")
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            check_cancelled(cancel)
            if process.poll() is not None:
                raise RuntimeError(f"Serena exited with code {process.returncode}.")
            if serena_ready(port, self.on_language_servers):
                return
            cancel.wait(0.4)
        raise TimeoutError("Serena MCP did not respond before the timeout.")

    def watch_connection(self, serena, tunnel, health, cancel, restart=None):
        previous = None
        while not cancel.is_set():
            if restart is not None:
                try:
                    return restart.get_nowait()
                except Empty:
                    pass
            for label, process in (("Serena", serena), ("Tunnel", tunnel)):
                if process.poll() is not None:
                    raise RuntimeError(f"{label} exited with code {process.returncode}.")
            ready = tunnel_ready(health)
            if ready != previous:
                self.status("Tunnel is ready for ChatGPT" if ready else "Waiting for Tunnel to connect...")
                previous = ready
            cancel.wait(1)
