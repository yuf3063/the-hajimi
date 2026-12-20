"""Native Windows desktop awareness, window-edge perching, click-through, and global hotkeys."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QRect
from PySide6.QtGui import QGuiApplication

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

# Explicit 64-bit-safe Win32 signatures (prevents pointer truncation on x64 Windows)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.GetTickCount.restype = wintypes.DWORD
if hasattr(user32, "GetDpiForWindow"):
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT

# Win32 constants
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MONITOR_DEFAULTTONEAREST = 2

_SHELL_CLASSES = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "Windows.UI.Core.CoreWindow",
        "TaskListThumbnailWnd",
        "ForegroundStaging",
    }
)

_CODE_PROCS = frozenset(
    {
        "code.exe",
        "cursor.exe",
        "pycharm64.exe",
        "idea64.exe",
        "webstorm64.exe",
        "clion64.exe",
        "goland64.exe",
        "devenv.exe",
        "windowsterminal.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
        "sublime_text.exe",
        "notepad++.exe",
        "antigravity.exe",
        "windsurf.exe",
    }
)
_BROWSER_PROCS = frozenset(
    {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "arc.exe", "360chrome.exe"}
)
_MUSIC_PROCS = frozenset(
    {"cloudmusic.exe", "qqmusic.exe", "kugou.exe", "kuwomusic.exe", "spotify.exe", "foobar2000.exe", "musicbee.exe"}
)
_WORK_PROCS = frozenset(
    {
        "winword.exe",
        "excel.exe",
        "powerpnt.exe",
        "wps.exe",
        "et.exe",
        "wpp.exe",
        "obsidian.exe",
        "notion.exe",
        "typora.exe",
        "feishu.exe",
        "lark.exe",
        "dingtalk.exe",
        "wechat.exe",
        "weixin.exe",
        "qq.exe",
    }
)


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


@dataclass(frozen=True)
class WindowLedge:
    hwnd: int
    title: str
    process_name: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(frozen=True)
class ForegroundInfo:
    hwnd: int
    pid: int
    process_name: str
    title: str
    category: str
    is_fullscreen: bool
    rect: QRect


def _get_window_dpi_scale(hwnd: int) -> float:
    try:
        dpi = user32.GetDpiForWindow(wintypes.HWND(hwnd))
        if dpi and dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    screen = QGuiApplication.primaryScreen()
    return float(screen.devicePixelRatio()) if screen else 1.0


def _phys_rect_to_logical(hwnd: int, r: _RECT) -> QRect:
    scale = _get_window_dpi_scale(hwnd)
    left = int(round(r.left / scale))
    top = int(round(r.top / scale))
    right = int(round(r.right / scale))
    bottom = int(round(r.bottom / scale))
    return QRect(left, top, max(0, right - left), max(0, bottom - top))


def _get_dwm_rect(hwnd: int) -> _RECT | None:
    rect = _RECT()
    hr = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if hr != 0:
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return None
    return rect


def _is_window_cloaked(hwnd: int) -> bool:
    cloaked = wintypes.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        wintypes.DWORD(DWMWA_CLOAKED),
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return hr == 0 and cloaked.value != 0


def _get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
    return buf.value


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(wintypes.HWND(hwnd), buf, length + 1)
    return buf.value.strip()


def _get_process_name(pid: int) -> str:
    if pid <= 0:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
    except Exception:
        pass
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _get_window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def classify_app(process_name: str, title: str) -> str:
    proc = process_name.lower()
    low_title = title.lower()
    if proc in _MUSIC_PROCS:
        return "music"
    if proc in _CODE_PROCS:
        return "code"
    if proc in _BROWSER_PROCS:
        if any(k in low_title for k in ("网易云音乐", "qq音乐", "spotify", "youtube music")):
            return "music"
        return "browser"
    if proc in _WORK_PROCS:
        return "work"
    return "other"


def get_foreground_window_info(own_pid: int | None = None) -> ForegroundInfo | None:
    hwnd = int(user32.GetForegroundWindow())
    if not hwnd:
        return None
    pid = _get_window_pid(hwnd)
    if own_pid is not None and pid == own_pid:
        return None
    cls = _get_window_class(hwnd)
    if cls in _SHELL_CLASSES:
        return None
    phys = _get_dwm_rect(hwnd)
    if phys is None:
        return None
    proc = _get_process_name(pid)
    title = _get_window_title(hwnd)

    # Fullscreen check against the monitor hosting this window
    is_fs = False
    try:
        hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(mi)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            m = mi.rcMonitor
            if (
                phys.left <= m.left + 4
                and phys.top <= m.top + 4
                and phys.right >= m.right - 4
                and phys.bottom >= m.bottom - 4
                and proc.lower() not in ("explorer.exe", "shellexperiencehost.exe")
            ):
                is_fs = True
    except Exception:
        pass

    return ForegroundInfo(
        hwnd=hwnd,
        pid=pid,
        process_name=proc,
        title=title,
        category=classify_app(proc, title),
        is_fullscreen=is_fs,
        rect=_phys_rect_to_logical(hwnd, phys),
    )


def get_window_ledge(hwnd: int) -> WindowLedge | None:
    """Fetch current logical rect of a specific window if still visible and unminimized."""
    h = wintypes.HWND(hwnd)
    if not user32.IsWindow(h) or not user32.IsWindowVisible(h) or user32.IsIconic(h):
        return None
    if _is_window_cloaked(hwnd):
        return None
    phys = _get_dwm_rect(hwnd)
    if phys is None:
        return None
    logical = _phys_rect_to_logical(hwnd, phys)
    if logical.width() < 220 or logical.height() < 120:
        return None
    pid = _get_window_pid(hwnd)
    return WindowLedge(
        hwnd=hwnd,
        title=_get_window_title(hwnd),
        process_name=_get_process_name(pid),
        left=logical.left(),
        top=logical.top(),
        right=logical.right(),
        bottom=logical.bottom(),
    )


def get_perchable_windows(own_pid: int | None = None, limit: int = 12) -> list[WindowLedge]:
    """Enumerate visible top-level windows in Z-order whose top title bar can host Hakimi."""
    own_pid = own_pid if own_pid is not None else os.getpid()
    results: list[WindowLedge] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd_val: int, _lparam: int) -> bool:
        if len(results) >= limit:
            return False
        hwnd = int(hwnd_val)
        if not user32.IsWindowVisible(wintypes.HWND(hwnd)) or user32.IsIconic(wintypes.HWND(hwnd)):
            return True
        if _is_window_cloaked(hwnd):
            return True
        pid = _get_window_pid(hwnd)
        if pid == own_pid:
            return True
        cls = _get_window_class(hwnd)
        if cls in _SHELL_CLASSES:
            return True
        exstyle = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        if exstyle & WS_EX_TOOLWINDOW:
            return True
        title = _get_window_title(hwnd)
        if not title:
            return True
        phys = _get_dwm_rect(hwnd)
        if phys is None:
            return True
        logical = _phys_rect_to_logical(hwnd, phys)
        # Need reasonable window size and enough headspace above top edge
        if logical.width() < 280 or logical.height() < 160:
            return True
        if logical.top() < 45:
            return True
        results.append(
            WindowLedge(
                hwnd=hwnd,
                title=title,
                process_name=_get_process_name(pid),
                left=logical.left(),
                top=logical.top(),
                right=logical.right(),
                bottom=logical.bottom(),
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    return results


def detect_music_playing(own_pid: int | None = None) -> str | None:
    """Lightweight check for an open music player window (non-blocking, privacy-safe)."""
    own_pid = own_pid if own_pid is not None else os.getpid()
    found: list[str] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd_val: int, _lparam: int) -> bool:
        hwnd = int(hwnd_val)
        if not user32.IsWindowVisible(wintypes.HWND(hwnd)):
            return True
        pid = _get_window_pid(hwnd)
        if pid == own_pid:
            return True
        proc = _get_process_name(pid).lower()
        if proc in _MUSIC_PROCS:
            title = _get_window_title(hwnd)
            if title and (" - " in title or "网易" not in title and len(title) > 2):
                found.append(proc)
                return False
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found[0] if found else None


def get_idle_seconds() -> float:
    """Seconds since last global keyboard/mouse input on Windows."""
    lii = _LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(lii)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    tick = kernel32.GetTickCount()
    elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def set_window_click_through(hwnd: int, enabled: bool) -> None:
    """Toggle WS_EX_TRANSPARENT on a layered Qt frameless window."""
    if not hwnd:
        return
    h = wintypes.HWND(hwnd)
    style = user32.GetWindowLongW(h, GWL_EXSTYLE)
    if enabled:
        style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
    else:
        style &= ~WS_EX_TRANSPARENT
    user32.SetWindowLongW(h, GWL_EXSTYLE, style)


# --- Native Global Hotkey (WM_HOTKEY) ---

_MOD_MAP = {
    "Alt": MOD_ALT,
    "Ctrl+Alt": MOD_CONTROL | MOD_ALT,
    "Ctrl+Shift": MOD_CONTROL | MOD_SHIFT,
    "Alt+Shift": MOD_ALT | MOD_SHIFT,
}

_VK_MAP = {
    "Space": 0x20,
    "H": ord("H"),
    "K": ord("K"),
    "M": ord("M"),
    "J": ord("J"),
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
}


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Receives Windows WM_HOTKEY messages inside the Qt event loop."""

    HOTKEY_ID = 0x484B  # 'HK'

    def __init__(self, on_triggered: Callable[[], None]) -> None:
        super().__init__()
        self._on_triggered = on_triggered
        self._registered = False

    def register(self, mod_name: str, key_name: str) -> bool:
        self.unregister()
        mods = _MOD_MAP.get(mod_name, MOD_ALT) | MOD_NOREPEAT
        vk = _VK_MAP.get(key_name, 0x20)
        ok = bool(user32.RegisterHotKey(None, self.HOTKEY_ID, mods, vk))
        self._registered = ok
        return ok

    def unregister(self) -> None:
        if self._registered:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
            self._registered = False

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    self._on_triggered()
                    return True, 0
            except Exception:
                pass
        return False, 0
