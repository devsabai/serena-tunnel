# Serena Tunnel Portable

Portable Python and Tkinter app for running Serena MCP and OpenAI Secure MCP Tunnel. The packaged executable in this project targets Windows x64.

## Run on another computer

1. Copy `Serena-Tunnel-Portable.exe` to a writable folder and open it.
2. Select a **Project folder** and enter the **Tunnel ID** and **Runtime API Key** from OpenAI Platform. Associate the tunnel with the ChatGPT workspace you plan to use.
3. Select **Set up and connect** and confirm the first-run download. The app reuses an available `uv` or downloads it from Astral, then prepares Python 3.13, Serena, and `tunnel-client` in the `data` folder next to the executable. Setup needs internet access and runs with normal user permissions.
4. Once the app shows **Tunnel is ready for ChatGPT**, go to **ChatGPT Plugins → Add custom MCP server → Tunnel**, select the same Tunnel ID, and test a Serena tool.

Use **Save settings** to keep your inputs without connecting. The app also saves them when you connect, minimize to the tray, or exit. The project folder, Tunnel ID, and edit preference are stored in `data/settings.json`. Each Runtime API Key is saved as plain text in `data/runtime-keys/<Tunnel-ID>.txt`. Leave the key field blank to reuse the saved file.

Copy both the executable and the `data` folder to reuse the same settings and key on another computer. If you upgraded from a version that used Windows Credential Manager, open the new executable once on the original Windows account to copy the saved key for the configured tunnel into the portable folder. Anyone with access to the text file can read the key.

The app connects automatically on subsequent launches when the required components, project folder, and key are available. It starts in read-only mode by default. Select **Allow ChatGPT to edit project files** to expose Serena’s editing tools, subject to the ChatGPT workspace permissions.

**Activity Log** shows app and installation messages. **Serena** and **Tunnel** each show their own live process output. Tunnel diagnostics appear in the **Tunnel** tab.

Choose **Minimize to tray** or use the Windows minimize button to hide the window while Serena and Tunnel continue running. Click the notification area icon to reopen the window, or right-click it for **Open Serena Tunnel** and **Exit**. **Stop** stops both processes and leaves the app open. Closing the window or choosing **Exit** stops both processes and exits the app.

After moving the `data` folder, select the project folder on the new computer and let the app prepare Serena at the new location if prompted.

## Run from source or build the executable

Run the source on Windows with Python 3.13 and Tkinter.

```powershell
python app.py
```

With PyInstaller available, build the portable executable.

```powershell
python -m PyInstaller --onefile --windowed --name Serena-Tunnel-Portable app.py
```

Find the result at `dist\Serena-Tunnel-Portable.exe`. The executable includes Python and Tkinter. Serena and `tunnel-client` are prepared after the user confirms setup on the target computer.

[Serena documentation](https://oraios.github.io/serena/) · [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
