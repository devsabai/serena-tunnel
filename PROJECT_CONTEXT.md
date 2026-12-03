# Serena Tunnel Portable Project Context

Handoff snapshot from 2026-12-04. See the [README](README.md) for end-user setup and operation.

## Purpose and current behavior

Serena Tunnel Portable is an English-language Windows desktop app built with Python 3.13 and Tkinter. It prepares Serena and the official OpenAI `tunnel-client`, then connects the selected local project to ChatGPT through OpenAI Secure MCP Tunnel. The distributable is a single Windows x64 executable. Initial setup downloads the required components into a writable `data` folder next to the executable after the user confirms.

- **Activity Log**, **Serena**, and **Tunnel** are separate tabs in that order. Serena and Tunnel display live process output. **Run diagnostics** uses `tunnel-client doctor` and displays its output in the Tunnel tab.
- The app saves the project folder, Tunnel ID, and edit preference. It starts the connection automatically when reopened if the components, project directory, and saved key are ready. Serena exposes read tools by default, with an explicit option to enable a limited set of project edits.
- **Minimize to tray** and the window minimize button leave the connection running. The tray icon reopens the window and offers **Exit**. **Stop**, closing the window, or **Exit** stops the active processes.

## Source map

| File | Responsibility |
| --- | --- |
| [app.py](app.py) | Tkinter entry point, settings form, log tabs, download confirmation, background work, and tray behavior. |
| [bridge.py](bridge.py) | Portable data paths and settings, API key files, downloads and SHA-256 checks, component setup, MCP startup, and process health. |
| [windows_support.py](windows_support.py) | Windows Job Object for process-tree cleanup and read access to legacy Credential Manager entries. |
| [windows_tray.py](windows_tray.py) | Native Windows notification-area icon, callbacks, and context menu through `ctypes`. |

Serena listens on an ephemeral loopback port using Streamable HTTP. The app checks its `/mcp` handshake before running the tunnel client. It reads the client's loopback `/readyz` endpoint for the ready status. The configured runtime key is passed to the tunnel client through `CONTROL_PLANE_API_KEY` and is masked in captured output. The Serena process uses its own environment and its configuration under `data/serena-data`.

## Portable data and Git

| Path | Contents |
| --- | --- |
| `data/settings.json` | Project folder, Tunnel ID, and edit preference. |
| `data/runtime-keys/<Tunnel-ID>.txt` | Plaintext Runtime API Key for that tunnel. The key field stays blank when reusing the saved file. |
| `data/bin/`, `data/uv-tools/`, `data/uv-python/`, `data/uv-cache/` | Component executables, Serena's managed Python environment, and download cache. |
| `data/installed-at.txt` | Setup path used to detect a move that requires rebuilding Serena's launcher. |
| `dist/Serena-Tunnel-Portable.exe` | Generated Windows x64 executable. |

Commit the source and documentation. Git ignores `data/`, `.build/`, `build/`, `dist/`, generated specs, and Python bytecode caches. Transfer a saved key outside Git. To carry it to another machine, copy the executable and its `data` folder together and select the new project directory if its path differs. The app may ask to prepare Serena again after a move.

For an upgrade from the Credential Manager version, open the new executable on the original Windows account once. On startup it copies the saved key for the configured tunnel into a text file if the file is absent. The original Credential Manager entry is retained. For isolated development runs, set `SERENA_TUNNEL_HOME` to a separate absolute directory before starting the app.

## Build on a fresh Windows checkout

Use Windows x64 and Python 3.13 with Tkinter. Source mode uses the standard library. The previous executable was built with Python 3.13.12 and PyInstaller 6.22.3.

```powershell
python --version
python -m py_compile app.py bridge.py windows_support.py windows_tray.py
python -m venv .build\venv
.\.build\venv\Scripts\python.exe -m pip install PyInstaller==6.22.3
.\.build\venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --name Serena-Tunnel-Portable --specpath .build --workpath .build\pyinstaller app.py
```

Run `python app.py` to work from source, or use the executable in `dist/` after building. An ordinary Git checkout supplies the source files. Build the executable again in the new environment.

## Verification and next live check

The Windows x64 executable was built and inspected. Local checks covered settings and plaintext key migration with sample values, key reuse after copying the data folder, live log routing with simulated processes, Windows process cleanup, and registration and removal of the tray icon with Windows Shell. The Serena and `tunnel-client` archives were downloaded for inspection. The development run left their installation and live ChatGPT connection pending.

On the target Windows machine, confirm first-run setup, choose a test project folder, and connect with an authorized Tunnel ID and Runtime API Key. Once the app reports readiness, add that tunnel in **ChatGPT Plugins → Add custom MCP server → Tunnel** and run a read operation such as `list_dir` against the test project. Then verify that minimizing keeps the connection usable and exiting stops both processes.
