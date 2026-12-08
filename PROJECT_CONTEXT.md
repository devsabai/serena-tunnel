# Serena Tunnel Portable Project Context

Handoff snapshot from 2026-12-04. See the [README](README.md) for end-user setup and operation.

## Purpose and current behavior

Serena Tunnel Portable is an English-language Windows desktop app built with Python 3.13 and pywebview. The Compact console interface uses local HTML, CSS, and JavaScript with the Windows-installed Microsoft Edge WebView2 Evergreen Runtime. The Windows x64 release includes the executable, Python, and UI files. Initial setup downloads Serena, the official OpenAI `tunnel-client`, and their dependencies into `data/` after the user confirms.

- **Activity Log**, **Serena**, and **Tunnel** are separate tabs in that order. Serena has **Overview** (the native loopback dashboard) and **Process logs** views; Tunnel contains only tunnel output/diagnostics. The dashboard URL is reported by the owned Serena child process, cleared on stop/restart and loaded in a sandboxed cross-origin iframe with a local browser fallback. The launcher overrides the dashboard's network binding and auto-open behavior in memory. **Run diagnostics** uses `tunnel-client doctor` and displays its output in the Tunnel tab.
- The app opens in **Stopped** and starts the runtime only after **Connect** or **Run diagnostics**. It saves the project folder, Tunnel ID, and edit preference. Serena exposes read tools, including `get_current_config`, by default, with an explicit option to enable a limited set of project edits.
- A saved project profile contains a display name, folder, and optional language server IDs. The selected profile applies an explicit list to Serena's `project.local.yml` at startup. **Restart Serena** reopens the selected project on the same local port while the existing Tunnel process continues running.
- The **Language Server** status below the console shows the names Serena reports for the active project after connection or restart. Selected profile values are marked separately while stopped. A reported name describes configuration. Use a symbol lookup to verify a functioning language server.
- **Minimize to tray** and the window minimize button leave the connection running. The tray icon reopens the window and offers **Exit**. **Stop**, closing the window, or **Exit** stops the active processes.

## Source map

| File | Responsibility |
| --- | --- |
| [app.py](app.py) | WebView2 entry point and Python API for project selection, settings, log streams, startup, cancellation, and restart. |
| [ui/](ui/) | Local Compact console interface with a project toolbar, settings and profile dialogs, and a persistent Language Server status. |
| [bridge.py](bridge.py) | Portable data paths and settings, API key files, downloads and SHA-256 checks, component setup, MCP startup, and process health. |
| [project_profiles.py](project_profiles.py) | Validation and JSON storage for named projects and language server selections. |
| [windows_support.py](windows_support.py) | Windows Job Object for process-tree cleanup and read access to legacy Credential Manager entries. |
| [windows_tray.py](windows_tray.py) | WinForms notification-area icon, context menu, and navigation guard for the local UI. |

Serena listens on an ephemeral loopback port using Streamable HTTP. The app checks its `/mcp` handshake before running the tunnel client. It reads the client's loopback `/readyz` endpoint for the ready status. The configured runtime key is passed to the tunnel client through `CONTROL_PLANE_API_KEY` and is masked in captured output. Child processes use a private PATH, profile, cache, and temporary directory. Setup runs the local `uv` with registry registration and global Python launchers disabled. It prepares Serena and its dependencies in a local package directory and launches the Serena entry point with the managed local Python. The launcher selects the tools interface explicitly on Serena versions that expose `--agent-interface`. Older versions already use that interface.

Every connection and diagnostic run checks PyPI for Serena and GitHub Releases for `tunnel-client`. The installer requests the exact published Serena version. `uv` may build dependencies from source in the private cache because Serena 2.1.0 depends on `proxy-tools`, which has no wheel. A failed release check or update stops startup with a message in **Activity Log**.

## Portable data and Git

| Path | Contents |
| --- | --- |
| `data/settings.json` | Project folder, Tunnel ID, and edit preference. |
| `data/projects.json` | Saved project names, paths, and language server IDs. |
| `data/runtime-keys/<Tunnel-ID>.txt` | Plaintext Runtime API Key for that tunnel. The key field stays blank when reusing the saved file. |
| `data/bin/`, `data/uv-python/`, `data/serena-packages/`, `data/uv-cache/` | Private `uv` and `tunnel-client` executables, the managed Python interpreter, installed Serena wheels, and download cache. |
| `data/runtime.json` | Relative path to the managed Python executable and SHA-256 of the installed tunnel release archive. |
| `data/profile/`, `data/tmp/`, `data/serena-data/` | Private process profile, temporary files, and Serena configuration. |
| `data/webview-profile/` | Per-app WebView2 browser profile. |
| `dist/Serena-Tunnel-Portable/` | Generated Windows x64 executable and its `_internal/` runtime. |
| `dist/Serena-Tunnel-Portable-WebView2.zip` | Windows x64 WebView2 release archive. The target system supplies the browser runtime. |

Commit the source and documentation. Git ignores `data/`, `.build/`, `build/`, `dist/`, generated specs, and Python bytecode caches. Transfer a saved key outside Git by copying the entire release folder with its `data/` to another Windows x64 machine with WebView2 Evergreen Runtime. Select the new project folder if its path changed. For an upgrade from the previous portable executable, extract the new ZIP to a separate folder and copy the old `data/` beside the new executable.

For an upgrade from the Credential Manager version, select **Save settings** or **Connect** on the original Windows account. The app copies the saved key for the configured tunnel into a text file if the file is absent. The original Credential Manager entry is retained. For isolated development runs, set `SERENA_TUNNEL_HOME` to a separate absolute directory before starting source mode.

## Build on a fresh Windows checkout

Use Windows x64, Python 3.13, and Microsoft Edge WebView2 Evergreen Runtime. The portable release uses PyInstaller 6.22.3 and pywebview 6.2.

```powershell
python --version
python -m py_compile app.py bridge.py project_profiles.py windows_support.py windows_tray.py
python -m venv .build\venv
.\.build\venv\Scripts\python.exe -m pip install -r requirements.txt PyInstaller==6.22.3
$ui = (Resolve-Path ui).Path
.\.build\venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --name Serena-Tunnel-Portable --specpath .build --workpath .build\pyinstaller --add-data "${ui}:ui" --exclude-module tkinter --exclude-module setuptools --exclude-module wheel app.py
```

Run `.\.build\venv\Scripts\python.exe app.py` to work from source, or open `dist/Serena-Tunnel-Portable/Serena-Tunnel-Portable.exe` after building. Keep `_internal/` beside the executable. An ordinary Git checkout supplies the source files. Build the release folder again in the new environment.

## Verification and next live check

The ZIP was extracted and the executable opened and closed on Windows WebView2. The Compact console checks covered stopped startup, saving and loading project and key data, setup confirmation, per-process log routing, language status, changing the active profile through restart, and minimizing while a simulated connection ran. The backend change before the WebView2 migration was tested on loopback with Serena 2.1.0. A Python fixture returned a function symbol using `get_symbols_overview` with `python_ty`. Live ChatGPT tunnel verification uses the target environment's credentials and project.

On the target Windows machine, confirm first-run setup, choose a test project folder, and connect with an authorized Tunnel ID and Runtime API Key. Once the app reports readiness, add that tunnel in **ChatGPT Plugins → Add custom MCP server → Tunnel** and run a read operation such as `list_dir` against the test project. Then verify that minimizing keeps the connection usable and exiting stops both processes.
