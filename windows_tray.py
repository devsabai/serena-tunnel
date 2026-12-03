"""Native Windows notification area icon for the Tk desktop window."""

import ctypes as ct
from ctypes import wintypes as wt

from windows_support import _api


LRESULT = ct.c_ssize_t
SUBCLASS_PROC = ct.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                              ct.c_size_t, ct.c_size_t)
TRAY_MESSAGE = 0x8001  # WM_APP + 1
ICON_ID = 1
NIM_ADD, NIM_DELETE, NIM_SETFOCUS, NIM_SETVERSION = 0, 2, 3, 4
WM_CONTEXTMENU, WM_RBUTTONUP, WM_LBUTTONDBLCLK = 0x007B, 0x0205, 0x0203
NIN_SELECT, NIN_KEYSELECT = 0x0400, 0x0401


class NotifyIconData(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("window", wt.HWND), ("icon_id", wt.UINT),
        ("flags", wt.UINT), ("message", wt.UINT), ("icon", wt.HICON),
        ("tooltip", wt.WCHAR * 128), ("state", wt.DWORD), ("state_mask", wt.DWORD),
        ("info", wt.WCHAR * 256), ("version", wt.UINT), ("info_title", wt.WCHAR * 64),
        ("info_flags", wt.DWORD), ("guid", ct.c_ubyte * 16), ("balloon_icon", wt.HICON),
    ]


class TrayIcon:
    def __init__(self, tk_window, on_action):
        self.on_action = on_action
        self.visible = False
        get_ancestor = _api("user32", "GetAncestor", wt.HWND, wt.HWND, wt.UINT)
        self.window = get_ancestor(tk_window, 2) or tk_window  # GA_ROOT
        self.notify = _api("shell32", "Shell_NotifyIconW", wt.BOOL,
                           wt.DWORD, ct.POINTER(NotifyIconData))
        self.default_proc = _api("comctl32", "DefSubclassProc", LRESULT,
                                 wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.remove_subclass = _api("comctl32", "RemoveWindowSubclass", wt.BOOL,
                                    wt.HWND, SUBCLASS_PROC, ct.c_size_t)
        add_subclass = _api("comctl32", "SetWindowSubclass", wt.BOOL,
                            wt.HWND, SUBCLASS_PROC, ct.c_size_t, ct.c_size_t)
        register_message = _api("user32", "RegisterWindowMessageW", wt.UINT, wt.LPCWSTR)
        load_icon = _api("user32", "LoadIconW", wt.HICON, wt.HINSTANCE, ct.c_void_p)
        self.taskbar_created = register_message("TaskbarCreated")
        self.data = NotifyIconData(size=ct.sizeof(NotifyIconData), window=self.window,
                                   icon_id=ICON_ID, flags=0x87, message=TRAY_MESSAGE,
                                   icon=load_icon(None, 32512), tooltip="Serena Tunnel")
        self.callback = SUBCLASS_PROC(self.window_proc)
        if not self.data.icon or not add_subclass(self.window, self.callback, ICON_ID, 0):
            raise OSError("The Windows tray icon could not be initialized.")

    def show(self):
        if self.visible:
            return
        if not self.notify(NIM_ADD, ct.byref(self.data)):
            raise OSError("Windows did not accept the tray icon.")
        self.visible = True
        self.data.version = 4  # NOTIFYICON_VERSION_4
        self.notify(NIM_SETVERSION, ct.byref(self.data))

    def hide(self):
        if self.visible:
            self.notify(NIM_DELETE, ct.byref(self.data))
            self.visible = False

    def close(self):
        self.hide()
        self.remove_subclass(self.window, self.callback, ICON_ID)

    def window_proc(self, hwnd, message, wparam, lparam, *_):
        if message == TRAY_MESSAGE and self.visible:
            event = lparam & 0xFFFF
            if event in (NIN_SELECT, NIN_KEYSELECT, WM_LBUTTONDBLCLK):
                self.on_action("open")
            elif event in (WM_CONTEXTMENU, WM_RBUTTONUP):
                self.open_menu()
            return 0
        if self.taskbar_created and message == self.taskbar_created and self.visible:
            self.visible = False
            try:
                self.show()
            except OSError:
                self.on_action("open")
        return self.default_proc(hwnd, message, wparam, lparam)

    def open_menu(self):
        create_menu = _api("user32", "CreatePopupMenu", wt.HMENU)
        append_menu = _api("user32", "AppendMenuW", wt.BOOL,
                           wt.HMENU, wt.UINT, ct.c_size_t, wt.LPCWSTR)
        destroy_menu = _api("user32", "DestroyMenu", wt.BOOL, wt.HMENU)
        cursor = _api("user32", "GetCursorPos", wt.BOOL, ct.POINTER(wt.POINT))
        foreground = _api("user32", "SetForegroundWindow", wt.BOOL, wt.HWND)
        track = _api("user32", "TrackPopupMenu", wt.UINT, wt.HMENU, wt.UINT,
                     ct.c_int, ct.c_int, ct.c_int, wt.HWND, ct.c_void_p)
        post = _api("user32", "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        menu = create_menu()
        if not menu:
            return
        try:
            append_menu(menu, 0, 1, "Open Serena Tunnel")
            append_menu(menu, 0, 2, "Exit")
            point = wt.POINT()
            cursor(ct.byref(point))
            foreground(self.window)
            selection = track(menu, 0x182, point.x, point.y, 0, self.window, None)
            post(self.window, 0, 0, 0)  # WM_NULL allows the next popup to take focus.
            self.notify(NIM_SETFOCUS, ct.byref(self.data))
            if selection in (1, 2):
                self.on_action("open" if selection == 1 else "exit")
        finally:
            destroy_menu(menu)
