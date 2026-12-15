"""Use the Audilege icon while the server occupies a classic Windows console."""
import atexit
import ctypes
from ctypes import wintypes as win


def set_console_icon(path):
    kernel = ctypes.WinDLL("kernel32")
    user = ctypes.WinDLL("user32")
    kernel.GetConsoleWindow.restype = win.HWND
    hwnd = kernel.GetConsoleWindow()
    # Windows Terminal manages its own taskbar button and hides the pseudo console.
    if not hwnd or not user.IsWindowVisible(win.HWND(hwnd)):
        return

    user.LoadImageW.argtypes = win.HINSTANCE, win.LPCWSTR, win.UINT, win.INT, win.INT, win.UINT
    user.LoadImageW.restype = win.HICON
    user.SendMessageTimeoutW.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM,
                                         win.UINT, win.UINT, ctypes.POINTER(win.WPARAM))
    user.SendMessageTimeoutW.restype = win.LPARAM
    WM_SETICON, WM_GETICON, SMTO_ABORTIFHUNG = 0x80, 0x7f, 2
    IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10

    def message(action, kind, icon=0):
        result = win.WPARAM()
        if user.SendMessageTimeoutW(hwnd, action, kind, icon, SMTO_ABORTIFHUNG, 500, ctypes.byref(result)):
            return result.value

    def restore(kind, icon, previous):
        if message(WM_GETICON, kind) == icon:
            message(WM_SETICON, kind, previous)
        user.DestroyIcon(win.HICON(icon))

    # ICON_SMALL / SM_CXSMICON for the title bar, ICON_BIG / SM_CXICON for the taskbar.
    for kind, metric in ((0, 49), (1, 11)):
        if hasattr(user, "GetSystemMetricsForDpi"):
            size = user.GetSystemMetricsForDpi(metric, user.GetDpiForWindow(win.HWND(hwnd)))
        else:
            size = user.GetSystemMetrics(metric)
        icon = user.LoadImageW(None, str(path), IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if icon:
            previous = message(WM_SETICON, kind, icon)
            if previous is not None:
                atexit.register(restore, kind, icon, previous)
            else:
                user.DestroyIcon(win.HICON(icon))
