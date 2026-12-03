"""Portable Tkinter launcher for Serena and OpenAI Secure MCP Tunnel."""

import ctypes
import msvcrt
from pathlib import Path
from queue import Empty, Queue
import sys
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from bridge import Bridge, Cancelled, KEYS_URL, PLUGINS_URL, TUNNEL_ID, TUNNELS_URL
from bridge import Settings, data_directory, load_runtime_key, load_settings, save_runtime_key, save_settings
from windows_tray import TrayIcon


class App:
    def __init__(self, root, home):
        self.root = root
        self.home = home
        self.cancel = None
        self.closing = False
        self.tray = None
        self.events = Queue()
        self.bridge = Bridge(home, self.queue_log,
                            lambda status: self.events.put(("status", status)))
        settings = load_settings(home)
        self.project = tk.StringVar(value=settings.project)
        self.tunnel_id = tk.StringVar(value=settings.tunnel_id)
        self.api_key = tk.StringVar()
        self.allow_edits = tk.BooleanVar(value=settings.allow_edits)
        self.status = tk.StringVar(value="Stopped")
        self.components = tk.StringVar()
        self.fields = []
        self.build_ui()
        self.refresh_components()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Unmap>", self.on_window_unmapped, add="+")
        root.after(100, self.process_events)
        root.after_idle(self.autostart)

    def build_ui(self):
        self.root.title("Serena Tunnel")
        self.root.geometry("940x660")
        self.root.minsize(680, 530)
        style = ttk.Style(self.root)
        style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 20, "bold"))
        style.configure("Status.TLabel", font=("Segoe UI", 11, "bold"))
        frame = ttk.Frame(self.root, padding=22)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(9, weight=1)

        ttk.Label(frame, text="Serena Tunnel", style="Title.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Button(frame, text="Minimize to tray", command=self.minimize_to_tray).grid(row=0, column=2, sticky="e")
        ttk.Label(frame, textvariable=self.status, style="Status.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(3, 2))
        ttk.Label(frame, textvariable=self.components).grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 16))

        self.add_field(frame, 3, "Project folder", self.project)
        browse = ttk.Button(frame, text="Browse...", command=self.browse)
        browse.grid(row=3, column=2, sticky="ew", padx=(9, 0), pady=3)
        self.fields.append(browse)
        self.add_field(frame, 4, "Tunnel ID", self.tunnel_id)
        ttk.Button(frame, text="OpenAI Platform", command=lambda: webbrowser.open(TUNNELS_URL)).grid(row=4, column=2, sticky="ew", padx=(9, 0))
        self.add_field(frame, 5, "Runtime API Key", self.api_key, show="•")
        ttk.Button(frame, text="Create API key", command=lambda: webbrowser.open(KEYS_URL)).grid(row=5, column=2, sticky="ew", padx=(9, 0))
        ttk.Label(frame, text="Leave blank to use the key saved in data/runtime-keys.").grid(row=6, column=1, columnspan=2, sticky="w")
        edits = ttk.Checkbutton(frame, text="Allow ChatGPT to edit project files", variable=self.allow_edits)
        edits.grid(row=7, column=1, columnspan=2, sticky="w", pady=(7, 13))
        self.fields.append(edits)

        actions = ttk.Frame(frame)
        actions.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(0, 15))
        self.start_button = ttk.Button(actions, text="Connect", command=lambda: self.use_settings(False))
        self.start_button.pack(side="left")
        self.check_button = ttk.Button(actions, text="Run diagnostics", command=lambda: self.use_settings(True))
        self.check_button.pack(side="left", padx=8)
        self.stop_button = ttk.Button(actions, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        save = ttk.Button(actions, text="Save settings", command=self.save_inputs)
        save.pack(side="left", padx=8)
        self.fields.append(save)
        ttk.Button(actions, text="Open ChatGPT Plugins", command=lambda: webbrowser.open(PLUGINS_URL)).pack(side="right")

        self.tabs = ttk.Notebook(frame)
        self.tabs.grid(row=9, column=0, columnspan=3, sticky="nsew")
        self.log_tabs = {}
        self.log_views = {}
        for source, title in (("app", "Activity Log"), ("Serena", "Serena"), ("Tunnel", "Tunnel")):
            pane = ttk.Frame(self.tabs, padding=6)
            self.tabs.add(pane, text=title)
            self.log_tabs[source] = pane
            self.log_views[source] = self.add_console(pane)

    @staticmethod
    def add_console(parent):
        bar = ttk.Scrollbar(parent)
        bar.pack(side="right", fill="y")
        view = tk.Text(parent, width=36, height=9, wrap="char", state="disabled",
                       font="TkFixedFont", background="#17202b", foreground="#e6edf5",
                       selectbackground="#345883", selectforeground="#ffffff",
                       relief="flat", borderwidth=0, padx=8, pady=7, yscrollcommand=bar.set)
        view.pack(side="left", fill="both", expand=True)
        bar.configure(command=view.yview)
        return view

    def queue_log(self, line, source="app"):
        if source == "doctor":
            source, line = "Tunnel", f"[doctor] {line}"
        elif source == "uv":
            source, line = "app", f"[uv] {line}"
        self.events.put(("log", (source, line)))

    def add_field(self, frame, row, label, variable, **options):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 14), pady=5)
        entry = ttk.Entry(frame, textvariable=variable, **options)
        entry.grid(row=row, column=1, sticky="ew", pady=3)
        self.fields.append(entry)

    def browse(self):
        current = self.project.get()
        initial = current if current and Path(current).is_dir() else str(Path.home())
        folder = filedialog.askdirectory(parent=self.root, title="Choose a project folder", initialdir=initial)
        if folder:
            self.project.set(folder)

    def refresh_components(self):
        installed = self.bridge.installed()
        self.components.set("Serena and tunnel-client are installed" if installed else
                            "First run requires Serena and tunnel-client")
        self.start_button.configure(text="Connect" if installed else "Set up and connect")

    def read_settings(self):
        return Settings(self.project.get().strip(), self.tunnel_id.get().strip(),
                        self.allow_edits.get())

    def remember_inputs(self, settings):
        save_settings(self.home, settings)
        entered = self.api_key.get().strip()
        if entered:
            save_runtime_key(self.home, settings.tunnel_id, entered)
            self.api_key.set("")

    def save_inputs(self):
        try:
            self.remember_inputs(self.read_settings())
        except (ValueError, OSError) as exc:
            messagebox.showerror("Save settings", str(exc), parent=self.root)
        else:
            self.status.set("Settings saved")

    def autostart(self):
        try:
            settings = self.read_settings()
            key = load_runtime_key(self.home, settings.tunnel_id) if TUNNEL_ID.fullmatch(settings.tunnel_id) else None
            settings.validate()
            if key and self.bridge.installed():
                self.start_work(settings, key, False)
        except ValueError:
            self.status.set("Complete the settings and connect when ready")
        except OSError as exc:
            self.queue_log(f"Could not load the saved key: {exc}")
            self.status.set("Could not load the saved key. See the Activity Log.")

    def use_settings(self, check_only):
        if self.cancel is not None:
            return
        try:
            settings = self.read_settings()
            settings.validate()
            key = self.api_key.get().strip() or load_runtime_key(self.home, settings.tunnel_id)
            if not key:
                raise ValueError("Enter a Runtime API Key for this Tunnel ID.")
            if not self.bridge.installed() and not messagebox.askokcancel(
                "Set up components",
                "Download and set up any missing components in the data folder next to this app? "
                "This includes uv, Python 3.13, Serena, and tunnel-client.",
                parent=self.root,
            ):
                return
            self.remember_inputs(settings)
            self.start_work(settings, key, check_only)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Check settings", str(exc), parent=self.root)

    def start_work(self, settings, key, check_only):
        cancel = self.cancel = Event()
        self.set_busy(True)
        self.status.set("Preparing connection...")
        needs_setup = not self.bridge.installed()
        if needs_setup:
            self.tabs.select(self.log_tabs["app"])
        elif check_only:
            self.tabs.select(self.log_tabs["Tunnel"])

        def work():
            result = "Stopped"
            try:
                if needs_setup:
                    self.events.put(("status", "Setting up components in the data folder..."))
                    self.bridge.install(cancel)
                self.bridge.connect(settings, key, cancel, check_only)
                if check_only:
                    result = "Tunnel diagnostics passed"
            except Cancelled:
                pass
            except Exception as exc:
                if not cancel.is_set():
                    self.queue_log(str(exc).replace(key, "[redacted]"))
                    result = "Connection failed. See the Activity Log."
            finally:
                self.events.put(("done", result))

        Thread(target=work, daemon=True).start()

    def set_busy(self, active):
        for widget in [*self.fields, self.start_button, self.check_button]:
            widget.configure(state="disabled" if active else "normal")
        self.stop_button.configure(state="normal" if active else "disabled")

    def process_events(self):
        lines = {source: [] for source in self.log_views}
        for _ in range(200):
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == "log":
                source, line = value
                lines.get(source, lines["app"]).append(line)
            elif kind == "tray":
                if value == "open":
                    self.restore_window()
                elif value == "exit":
                    if self.close():
                        return
            elif kind == "status" and self.cancel and not self.cancel.is_set():
                self.status.set(value)
            elif kind == "done":
                self.cancel = None
                if self.closing:
                    self.finish_close()
                    return
                self.status.set(value)
                self.set_busy(False)
                self.refresh_components()
        for source, batch in lines.items():
            if batch:
                self.append_log(self.log_views[source], batch)
        self.root.after(100, self.process_events)

    @staticmethod
    def append_log(view, lines):
        follow = view.yview()[1] >= 0.99
        view.configure(state="normal")
        view.insert("end", "\n".join(lines) + "\n")
        excess = int(view.index("end-1c").split(".")[0]) - 1200
        if excess > 0:
            view.delete("1.0", f"{excess + 1}.0")
        if follow:
            view.see("end")
        view.configure(state="disabled")

    def stop(self):
        if self.cancel:
            self.cancel.set()
            self.status.set("Stopping...")
            self.stop_button.configure(state="disabled")

    def on_window_unmapped(self, event):
        if event.widget == self.root:
            self.root.after_idle(self.minimize_if_iconic)

    def minimize_if_iconic(self):
        if self.root.state() == "iconic":
            self.minimize_to_tray()

    def minimize_to_tray(self):
        if self.closing:
            return
        if self.cancel is None:
            try:
                self.remember_inputs(self.read_settings())
            except (ValueError, OSError) as exc:
                self.queue_log(str(exc))
        try:
            if self.tray is None:
                self.tray = TrayIcon(self.root.winfo_id(), lambda action: self.events.put(("tray", action)))
            self.tray.show()
        except OSError as exc:
            self.root.deiconify()
            messagebox.showerror("Minimize to tray", str(exc), parent=self.root)
            return
        self.root.withdraw()

    def restore_window(self):
        if self.tray:
            self.tray.hide()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def close(self):
        if self.closing:
            return False
        if self.cancel:
            self.closing = True
            self.stop()
            return False
        try:
            self.remember_inputs(self.read_settings())
        except (ValueError, OSError) as exc:
            self.restore_window()
            if not messagebox.askyesno("Exit Serena Tunnel", f"{exc}\n\nExit anyway?", parent=self.root):
                return False
        self.finish_close()
        return True

    def finish_close(self):
        self.closing = True
        if self.tray:
            self.tray.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()
    if getattr(sys, "frozen", False):
        # Let external executables load their own DLLs instead of PyInstaller's copies.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    home = data_directory()
    try:
        home.mkdir(parents=True, exist_ok=True)
        lock = (home / "app.lock").open("a+b")
    except OSError:
        messagebox.showerror("Could not open Serena Tunnel", "Move the app to a folder you can write to.", parent=root)
        root.destroy()
        return
    with lock:
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            messagebox.showinfo("Serena Tunnel", "Serena Tunnel is already running from this folder. "
                                "Check the Windows notification area if its window is hidden.", parent=root)
            root.destroy()
            return
        App(root, home)
        root.deiconify()
        root.mainloop()


if __name__ == "__main__":
    main()
