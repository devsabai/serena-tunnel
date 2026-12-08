# Serena Tunnel Portable

Portable Python app for running Serena MCP and OpenAI Secure MCP Tunnel. The Windows x64 release contains `Serena-Tunnel-Portable.exe` and `_internal/` with the app's Python runtime and interface files. The interface uses the Microsoft Edge WebView2 Evergreen Runtime installed on Windows. If the runtime is missing, get it from Microsoft before opening the app. [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)

## Run on another computer

1. Extract the release ZIP to a writable location and open `Serena-Tunnel-Portable.exe` inside the extracted folder. Keep `_internal/` next to the executable.
2. Select a **Project folder** and enter the **Tunnel ID** and **Runtime API Key** from OpenAI Platform. Associate the tunnel with the ChatGPT workspace you plan to use.
3. Select **Set up and connect** and confirm the first-run download. The app prepares its own `uv`, Python 3.13, Serena, and `tunnel-client` under `data/`. Setup needs internet access and runs with normal user permissions. The app leaves the Windows PATH, Python registry, and system Python environment untouched.
4. Once the app shows **Tunnel is ready for ChatGPT**, go to **ChatGPT Plugins → Add custom MCP server → Tunnel**, select the same Tunnel ID, and test a Serena tool.

Use **Save settings** to keep your inputs without connecting. The app also saves them when you connect, minimize to the tray, or exit. The project folder, Tunnel ID, and edit preference are stored in `data/settings.json`. Each Runtime API Key is saved as plain text in `data/runtime-keys/<Tunnel-ID>.txt`. Leave the key field blank to reuse the saved file.

Copy the entire extracted folder, including `_internal/` and `data/`, to another Windows x64 computer with WebView2 installed. The runtime paths are relative to that folder. To upgrade from the previous portable release, extract the new ZIP to its own folder and copy your existing `data/` beside the new executable. If you used the Credential Manager version, select **Save settings** or **Connect** on the original Windows account to migrate the configured tunnel's key. Anyone with access to the text file can read the key.

The app opens in **Stopped**. Select **Connect** or **Run diagnostics** to start the runtime. Serena uses read-only tools by default. Select **Allow ChatGPT to edit project files** to expose Serena’s editing tools, subject to the ChatGPT workspace permissions.

## Project profiles

Use **New project** beside **Project profile** to save a name, folder, and optional language server IDs. Select a saved profile from the dropdown and use **Edit** to change it. Profiles are stored in `data/projects.json`. **Manual folder** lets you connect to a folder without saving a profile. A profile name labels the app's selection. Serena retains the existing project's configured name.

Choose one or more language servers such as `python` or `typescript`. When Serena starts with a non-empty list, the app applies that list to `project.local.yml` in the project's Serena configuration folder. It preserves unrelated settings in that file. A blank profile list uses the project's existing Serena configuration. Select a project that contains corresponding source files, and check the Serena console for language server startup or dependency errors. [Supported languages and requirements](https://oraios.github.io/serena/01-about/020_programming-languages.html)

While connected, select **Restart Serena** to start the currently selected project with its latest settings. The existing Tunnel process and local port stay in place. **Active project** shows which project Serena has opened. If a client session was active during the restart, retry the tool call in a fresh chat or reconnect the plugin if needed.

## Connection and diagnostics

Before each connection or diagnostic run, the app checks the published Serena version on PyPI and the latest OpenAI `tunnel-client` release on GitHub. It updates the components whose versions have changed inside `data/`. The release check requires internet access. If it fails, the app displays the error in **Activity Log** and waits for the next connection attempt.

**Activity Log** shows app and installation messages. **Serena** has an **Overview** view embedding the native Serena dashboard and a **Process logs** view for the Serena process output. The dashboard includes current configuration, registered projects, tools, modes, contexts, usage, executions, logs and Serena's own configuration editor when supported by the runtime. **Tunnel** contains the tunnel process output and diagnostics.

The embedded dashboard is available only while this app's Serena process is running. The launcher requests its actual loopback URL, does not scan for other instances, and keeps it off the public tunnel. **Reload** refreshes the embedded view; **Open in browser** opens the same local dashboard if the embedded view is unavailable. On stop or restart, the old dashboard is detached. Dashboard changes that require a restart must be applied with **Restart Serena**. The launcher forces the dashboard to loopback with no independent auto-open window at startup; these are runtime overrides, not changes to the saved global configuration. The dashboard is a local administrative interface and can edit Serena configuration independently of the MCP read-only tool setting. Keep its secrets private. Do not share screenshots of unredacted global configuration.

The **Language Server** status below the console shows a profile selection before startup and the server names Serena reports after connection or restart. It also indicates when none are configured. A configured name confirms the project setting. To verify that semantic analysis works, run `get_symbols_overview` on a source file.

Use `get_current_config` from ChatGPT to inspect the active project and language server status. If a published app still has an older tool list, refresh its tools in the workspace app settings while the tunnel is connected. If Serena reports no configured language servers, select a project root with source files in a [supported language](https://oraios.github.io/serena/01-about/020_programming-languages.html). For an existing Serena project, check the `language_servers` setting in `.serena/project.yml`. Once a language server is available, try `get_symbols_overview` on a source file before testing symbol-based edits.

Choose **Minimize to tray** or use the Windows minimize button to hide the window while Serena and Tunnel continue running. Click the notification area icon to reopen the window, or right-click it for **Open Serena Tunnel** and **Exit**. **Stop** stops both processes and leaves the app open. Closing the window or choosing **Exit** stops both processes and exits the app.

After moving, select the project folder on the new computer if its path changed. The app uses its own runtime and passes a private PATH, profile, cache, and temporary directory to its processes. Languages that need an additional language server or SDK may need further configuration.

## Run from source or build the executable

Run the source on Windows with Python 3.13 and WebView2 Evergreen.

```powershell
python -m venv .build\venv
.\.build\venv\Scripts\python.exe -m pip install -r requirements.txt
.\.build\venv\Scripts\python.exe app.py
```

With PyInstaller available, build the portable executable.

```powershell
.\.build\venv\Scripts\python.exe -m pip install PyInstaller==6.22.3
.\.build\venv\Scripts\python.exe -m PyInstaller --onedir --windowed --name Serena-Tunnel-Portable --add-data "ui:ui" --exclude-module tkinter --exclude-module setuptools --exclude-module wheel app.py
```

Find the result in `dist\Serena-Tunnel-Portable\`. Distribute the whole folder. WebView2 stores its per-app profile under `data/webview-profile/`. The app prepares Serena and the tunnel components in `data/` after the user confirms setup.

[Serena documentation](https://oraios.github.io/serena/) · [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
