"""Portable Windows launcher for Serena and OpenAI Secure MCP Tunnel."""

import ctypes
from collections import deque
from dataclasses import asdict
from datetime import datetime
import msvcrt
from pathlib import Path
from queue import Queue
import sys
from threading import Event, RLock, Thread
import webbrowser
import winreg

import webview

from bridge import Bridge, Cancelled, KEYS_URL, PLUGINS_URL, TUNNEL_ID, TUNNELS_URL
from bridge import Settings, data_directory, load_runtime_key, load_settings, save_runtime_key, save_settings
from project_profiles import ProjectProfile, load_profiles, save_profiles
from windows_tray import attach_tray


TITLE = "Serena Tunnel"
MANUAL_PROJECT = "Manual folder"
RUNTIME_CLIENT = r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
HELP_PAGES = {"tunnels": TUNNELS_URL, "keys": KEYS_URL, "plugins": PLUGINS_URL}


class App:
    def __init__(self, home):
        self._home = home
        self._lock = RLock()
        self._logs = {source: deque(maxlen=1200) for source in ("app", "Serena", "Tunnel")}
        self._sequence = 0
        self._cancel = None
        self._restart = None
        self._closing = False
        self._restart_ready = False
        self._status = "Stopped"
        self._language_status = ""
        self._dashboard_url = ""
        self._active_project = ""
        self._active_selection = None
        self._revision = -1
        self._saved_key_revision = -1
        self._key = ""
        self._settings = load_settings(home)
        try:
            self._profiles = load_profiles(home)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            self._profiles = {}
            self._log(f"Could not load saved projects: {exc}")
        profile = self._profiles.get(self._settings.project_profile)
        self._settings = Settings(profile.path if profile else self._settings.project,
                                  self._settings.tunnel_id, self._settings.allow_edits,
                                  profile.name if profile else "")
        self._bridge = Bridge(home, self._log, self._set_status, self._report_languages, self._report_dashboard)
        self._installed = self._bridge.installed()
        self._log("Ready to connect." if self._installed else "Portable runtime setup is available.")

    def _log(self, line, source="app"):
        with self._lock:
            self._sequence += 1
            stamp = datetime.now().strftime("%H:%M:%S")
            self._logs.get(source, self._logs["app"]).append((self._sequence, stamp, line.rstrip()))

    def _set_status(self, status):
        with self._lock:
            if self._cancel and not self._cancel.is_set():
                self._status = status

    def _report_languages(self, servers):
        with self._lock:
            if self._cancel and not self._cancel.is_set():
                if servers is None:
                    self._language_status = "Status unavailable. See the Serena console."
                elif servers:
                    self._language_status = f"{', '.join(servers)} (configured)"
                else:
                    self._language_status = "No language servers configured for this project"

    def _report_dashboard(self, url):
        with self._lock:
            if not url or (self._cancel and not self._cancel.is_set()):
                self._dashboard_url = url

    def open_serena_dashboard(self):
        with self._lock:
            url = self._dashboard_url
            if not url or not self._cancel or self._cancel.is_set():
                raise ValueError("Serena dashboard is not available.")
        webbrowser.open(url)

    def _on_restart_ready(self, name):
        with self._lock:
            if self._cancel and not self._cancel.is_set():
                self._active_project = name
                self._restart_ready = True

    def _selection(self):
        profile = self._profiles.get(self._settings.project_profile)
        return self._settings.project, profile

    def _remember(self):
        if self._key:
            save_runtime_key(self._home, self._settings.tunnel_id, self._key)
        save_settings(self._home, self._settings)
        if self._key:
            self._saved_key_revision = self._revision
            self._key = ""

    def _form(self):
        return {"settings": asdict(self._settings),
                "profiles": [asdict(self._profiles[name]) for name in sorted(self._profiles, key=str.casefold)]}

    def initial_state(self):
        with self._lock:
            return self._form()

    def snapshot(self, source, after):
        with self._lock:
            lines = self._logs[source]
            profile = self._profiles.get(self._settings.project_profile)
            language_status = self._language_status
            if self._cancel is None:
                language_status = (f"{', '.join(profile.language_servers)} (selected)"
                                   if profile and profile.language_servers else "Uses project configuration")
            return {
                "installed": self._installed, "running": self._cancel is not None,
                "stopping": self._cancel is not None and self._cancel.is_set(),
                "restart_ready": self._restart_ready, "status": self._status,
                "active_project": self._active_project, "language_status": language_status,
                "dashboard_url": self._dashboard_url,
                "pending": self._restart_ready and self._selection() != self._active_selection,
                "saved_key_revision": self._saved_key_revision,
                "logs": [line for line in lines if line[0] > after],
            }

    def stage_settings(self, inputs, revision):
        with self._lock:
            if revision <= self._revision or self._closing:
                return
            self._revision = revision
            profile = self._profiles.get(inputs["project_profile"])
            path = profile.path if profile else inputs["project"].strip()
            tunnel_id = self._settings.tunnel_id
            allow_edits = self._settings.allow_edits
            if self._cancel is None:
                tunnel_id = inputs["tunnel_id"].strip()
                allow_edits = inputs["allow_edits"] is True
                self._key = inputs["api_key"].strip()
            self._settings = Settings(path, tunnel_id, allow_edits, profile.name if profile else "")

    def save_settings(self):
        with self._lock:
            if self._cancel or self._closing:
                return
            entered = bool(self._key)
            self._remember()
            if not entered and TUNNEL_ID.fullmatch(self._settings.tunnel_id):
                load_runtime_key(self._home, self._settings.tunnel_id)
            self._log("Settings saved.")

    def browse_folder(self, directory):
        start = Path(directory) if directory else Path.home()
        folders = self._window.create_file_dialog(webview.FileDialog.FOLDER,
                                                  directory=str(start if start.is_dir() else Path.home()))
        return folders[0] if folders else ""

    def save_project(self, original, name, path, servers):
        with self._lock:
            if self._closing:
                return self._form()
            if original and original not in self._profiles:
                raise ValueError("This project profile is no longer available.")
            profile = ProjectProfile.from_inputs(name, path, servers)
            names = {key.casefold() for key in self._profiles if key != original}
            if profile.name.casefold() in names | {MANUAL_PROJECT.casefold()}:
                raise ValueError("Choose a different project name.")
            updated = {key: value for key, value in self._profiles.items() if key != original}
            updated[profile.name] = profile
            save_profiles(self._home, updated)
            self._profiles = updated
            self._settings = Settings(profile.path, self._settings.tunnel_id,
                                      self._settings.allow_edits, profile.name)
            self._log(f"Saved project profile {profile.name}.")
            return self._form()

    def start_connection(self, check_only, confirm_setup):
        with self._lock:
            if self._cancel or self._closing:
                return {}
            settings = self._settings
            settings.validate()
            key = self._key or load_runtime_key(self._home, settings.tunnel_id)
            if not key:
                raise ValueError("Enter a Runtime API Key for this Tunnel ID in Settings.")
            if not self._installed and not confirm_setup:
                return {"confirm_setup": True}
            self._remember()
            self._cancel = Event()
            self._restart = None if check_only else Queue()
            self._active_selection = self._selection()
            self._status = "Preparing connection..."
            self._language_status = "Detecting language servers..."
            stream = "app" if not self._installed or not check_only else "Tunnel"
            Thread(target=self._work, args=(settings, key, check_only), daemon=True).start()
            return {"stream": stream}

    def _work(self, settings, key, check_only):
        result = "Stopped"
        cancel = self._cancel
        try:
            self._bridge.connect(settings, key, cancel, check_only, self._active_selection[1],
                                 self._restart, self._on_restart_ready)
            if check_only and not cancel.is_set():
                result = "Tunnel diagnostics passed"
        except Cancelled:
            pass
        except Exception as exc:
            if not cancel.is_set():
                self._log(str(exc).replace(key, "[redacted]"))
                result = "Connection failed. See the Activity Log."
        finally:
            with self._lock:
                self._cancel = None
                self._restart = None
                self._restart_ready = False
                self._active_project = ""
                self._dashboard_url = ""
                self._status = result
                self._installed = self._bridge.installed()
                closing = self._closing
            if closing:
                self._window.destroy()

    def restart_serena(self):
        with self._lock:
            if not self._restart_ready or self._closing:
                return False
            settings = self._settings
            settings.validate()
            self._remember()
            self._active_selection = self._selection()
            self._restart_ready = False
            self._status = "Restarting Serena..."
            self._dashboard_url = ""
            self._language_status = "Detecting language servers..."
            self._restart.put((settings, self._active_selection[1]))
            return True

    def stop(self):
        with self._lock:
            if self._cancel is not None:
                self._cancel.set()
                self._status = "Stopping..."
                self._dashboard_url = ""
                self._restart_ready = False

    def open_help(self, page):
        webbrowser.open(HELP_PAGES[page])

    def minimize_to_tray(self):
        self._window.minimize()

    def _save_before_hiding(self):
        with self._lock:
            if not self._cancel and not self._closing:
                try:
                    self._remember()
                except (ValueError, OSError) as exc:
                    self._log(f"Could not save settings: {exc}")

    def _close(self):
        with self._lock:
            if self._cancel:
                self._closing = True
                self.stop()
                return False
            try:
                self._remember()
            except (ValueError, OSError) as exc:
                if native_message("Exit Serena Tunnel", f"{exc}\n\nExit anyway?", flags=0x34) != 6:
                    return False
            self._closing = True
            return True

    def _set_up_window(self, window):
        self._window = window
        window.events.closing += self._close


def native_message(title, message, flags=0x10):
    return ctypes.windll.user32.MessageBoxW(None, message, title, flags)


def has_webview2():
    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY), (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(root, RUNTIME_CLIENT, 0, winreg.KEY_READ | view) as key:
                version, _ = winreg.QueryValueEx(key, "pv")
                if any(int(part) for part in version.split(".")):
                    return True
        except (OSError, AttributeError, ValueError):
            continue
    return False


def run_window(home):
    if not has_webview2():
        native_message(TITLE, "Microsoft Edge WebView2 Runtime is required. Install the Evergreen "
                              "Runtime from microsoft.com/edge/webview2, then reopen Serena Tunnel.")
        return
    from webview.platforms import winforms

    if winforms.renderer != "edgechromium":
        native_message(TITLE, "Update Microsoft Edge WebView2 Runtime and .NET Framework, "
                              "then reopen Serena Tunnel.")
        return

    app = App(home)
    url = (Path(__file__).resolve().parent / "ui" / "index.html").as_uri()
    window = webview.create_window(TITLE, url=url, js_api=app, width=960, height=680,
                                   min_size=(760, 510), background_color="#111522", text_select=True)
    app._set_up_window(window)
    window.events.before_show += lambda: attach_tray(window.native, url, app._save_before_hiding)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(home / "webview-profile"))


def main():
    if getattr(sys, "frozen", False):
        # Let external executables load their own DLLs instead of PyInstaller's copies.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    home = data_directory()
    try:
        home.mkdir(parents=True, exist_ok=True)
        lock = (home / "app.lock").open("a+b")
    except OSError:
        native_message(TITLE, "Move the app to a folder you can write to.")
        return
    with lock:
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            native_message(TITLE, "Serena Tunnel is already running from this folder. "
                                  "Check the Windows notification area if its window is hidden.", flags=0x40)
            return
        try:
            run_window(home)
        except Exception as exc:
            native_message(TITLE, f"Could not open the application.\n\n{exc}")


if __name__ == "__main__":
    main()
