import ctypes
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MONITORINFOEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


MonitorEnumProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(_RECT), wintypes.LPARAM
)


# Ohne Typangaben übergibt ctypes ein Fenster-Handle als 32-Bit-Zahl. Handles sind aber 64 Bit
# breit; bei ungünstigen Werten ginge das schief. Deshalb hat jeder verwendete Aufruf Typen.
user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
user32.EnumDisplayMonitors.argtypes = [
    wintypes.HDC,
    ctypes.POINTER(_RECT),
    MonitorEnumProc,
    wintypes.LPARAM,
]
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
]


@dataclass(frozen=True)
class WindowInfo:
    title: str
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class MonitorInfo:
    """Monitor mit physischem Bildschirmbereich im virtuellen Desktop.

    `name` ist der Gerätename, den auch Qt als `QScreen.name()` liefert (`\\\\.\\DISPLAY1`).
    """

    name: str
    left: int
    top: int
    width: int
    height: int


def list_monitors() -> list[MonitorInfo]:
    """Alle Monitore mit ihrer Lage in physischen Pixeln (Koordinaten des virtuellen Desktops)."""
    monitors: list[MonitorInfo] = []

    def callback(hmonitor, _hdc, _rect, _lparam) -> bool:
        info = _MONITORINFOEX()
        info.cbSize = ctypes.sizeof(_MONITORINFOEX)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            r = info.rcMonitor
            monitors.append(
                MonitorInfo(
                    info.szDevice, r.left, r.top, r.right - r.left, r.bottom - r.top
                )
            )
        return True

    user32.EnumDisplayMonitors(None, None, MonitorEnumProc(callback), 0)
    return monitors


def _is_capturable(hwnd: int) -> bool:
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex_style & WS_EX_TOOLWINDOW and not ex_style & WS_EX_APPWINDOW:
        return False
    cloaked = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return cloaked.value == 0


def list_windows() -> list[WindowInfo]:
    """Sichtbare Fenster mit Titel. Koordinaten in physischen Pixeln."""
    windows: list[WindowInfo] = []

    def callback(hwnd: int, _lparam: int) -> bool:
        if not _is_capturable(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)

        rect = _RECT()
        result = dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        if result != 0 and not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True

        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width > 0 and height > 0:
            windows.append(WindowInfo(buffer.value, rect.left, rect.top, width, height))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return windows


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
SW_RESTORE = 9

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def bring_to_front(hwnd: int) -> bool:
    """Holt ein Fenster in den Vordergrund.

    Windows erlaubt das einem Programm im Hintergrund normalerweise nicht, etwa wenn
    ein globaler Hotkey ein Fenster öffnen soll. Das Fenster bliebe dann hinter den
    anderen. Mit dem Eingabe-Thread des aktiven Fensters verbunden geht es trotzdem.
    """
    if user32.GetForegroundWindow() == hwnd:
        return True
    current = kernel32.GetCurrentThreadId()
    foreground = user32.GetForegroundWindow()
    target = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = bool(target) and target != current and bool(
        user32.AttachThreadInput(current, target, True)
    )
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.BringWindowToTop(hwnd)
        return bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(current, target, False)
