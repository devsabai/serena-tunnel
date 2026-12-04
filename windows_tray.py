"""WinForms notification icon and local navigation guard for the WebView2 window."""

from pathlib import Path
from urllib.parse import unquote, urlsplit


def attach_tray(native, page_url, save_before_hiding):
    from System.Drawing import SystemIcons
    from System.Windows.Forms import ContextMenuStrip, FormWindowState, MouseButtons, NotifyIcon

    icon = NotifyIcon()
    icon.Icon = SystemIcons.Application
    native.Icon = icon.Icon
    icon.Text = "Serena Tunnel"
    menu = ContextMenuStrip()
    icon.ContextMenuStrip = menu
    def local_path(url):
        if url.netloc:
            return Path(f"//{url.netloc}{unquote(url.path)}")
        return Path(unquote(url.path).lstrip("/"))

    page = local_path(urlsplit(page_url))

    def on_navigation(sender, event):
        target = urlsplit(str(event.Uri))
        if target.scheme != "file" or local_path(target) != page:
            event.Cancel = True

    def on_resize(sender, event):
        if native.WindowState == FormWindowState.Minimized and native.Visible:
            save_before_hiding()
            icon.Visible = True
            native.Hide()

    def restore(sender, event):
        native.WindowState = FormWindowState.Normal
        native.Show()
        native.Activate()
        icon.Visible = False

    def on_click(sender, event):
        if event.Button == MouseButtons.Left:
            restore(sender, event)

    def on_closed(sender, event):
        icon.Visible = False
        icon.Dispose()
        menu.Dispose()

    menu.Items.Add("Open Serena Tunnel").Click += restore
    menu.Items.Add("Exit").Click += lambda sender, event: native.Close()
    icon.MouseClick += on_click
    native.webview.NavigationStarting += on_navigation
    native.Resize += on_resize
    native.FormClosed += on_closed
