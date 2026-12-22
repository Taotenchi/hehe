"""Win32 / COM helper for hiding/restoring windows from the Windows 11 Taskbar
while keeping them running normally and visible in Alt+Tab.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import queue
import threading
import uuid
from dataclasses import dataclass
from typing import Callable

from hotkey_utils import HotkeySpec, MOD_NOREPEAT

# Pointer-sized Win32 types (safe on both 32-bit and 64-bit Windows)
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# Constants
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_OVERLAPPED = 0x00000000
GW_OWNER = 4
GA_ROOTOWNER = 3
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_APP = 0x8000

WM_TRAY_ICON = WM_USER + 101
WM_CMD_CALL = WM_APP + 1

SW_RESTORE = 9
WH_KEYBOARD_LL = 13
HC_ACTION = 0
LLKHF_ALTDOWN = 0x20

VK_TAB = 0x09
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LMENU = 0xA4
VK_RMENU = 0xA5

TIMER_REASSERT_ID = 1
TIMER_KEEPALIVE_ID = 2

# Tray icon constants
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
IDI_APPLICATION = 32512

# WinEventHook constants
WINEVENT_OUTOFCONTEXT = 0x0000
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MINIMIZEEND = 0x0017
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_NAMECHANGE = 0x800C
OBJID_WINDOW = 0

EXCLUDED_WINDOW_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
}

# Explicit Win32 signatures to prevent 64-bit pointer truncation
GetWindowLongPtrW = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
GetWindowLongPtrW.restype = ctypes.c_ssize_t

user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT

user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.PostMessageW.restype = wt.BOOL

user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.SendMessageW.restype = LRESULT

user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL

user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL

user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t

user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wt.BOOL

user32.LoadIconW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadIconW.restype = wt.HICON

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)
WINEVENTPROC = ctypes.WINFUNCTYPE(
    None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD
)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)

user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HANDLE
user32.UnhookWindowsHookEx.argtypes = [wt.HANDLE]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.CallNextHookEx.argtypes = [wt.HANDLE, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
user32.RegisterWindowMessageW.restype = wt.UINT
user32.CreateWindowExW.argtypes = [
    wt.DWORD,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.HWND,
    wt.HMENU,
    wt.HINSTANCE,
    wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.SetWinEventHook.argtypes = [
    wt.DWORD,
    wt.DWORD,
    wt.HMODULE,
    WINEVENTPROC,
    wt.DWORD,
    wt.DWORD,
    wt.DWORD,
]
user32.SetWinEventHook.restype = wt.HANDLE
user32.UnhookWinEvent.argtypes = [wt.HANDLE]
user32.UnhookWinEvent.restype = wt.BOOL
user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = wt.HMENU
user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.AppendMenuW.restype = wt.BOOL
user32.TrackPopupMenu.argtypes = [
    wt.HMENU,
    wt.UINT,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.HWND,
    ctypes.c_void_p,
]
user32.TrackPopupMenu.restype = wt.BOOL
user32.DestroyMenu.argtypes = [wt.HMENU]
user32.DestroyMenu.restype = wt.BOOL

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uTimeoutOrVersion", wt.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wt.HICON),
    ]


def _make_guid(guid_str: str) -> GUID:
    u = uuid.UUID(guid_str)
    g = GUID()
    g.Data1 = u.time_low
    g.Data2 = u.time_mid
    g.Data3 = u.time_hi_version
    g.Data4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
    return g


CLSID_TaskbarList = _make_guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")
IID_ITaskbarList = _make_guid("{56FDF342-FD6D-11d0-958A-006097C9A090}")


class _TaskbarListCOM:
    """Thin ctypes wrapper around Windows Shell ITaskbarList COM interface."""

    def __init__(self) -> None:
        self._ptr = ctypes.c_void_p()
        self._release = None
        self._hr_init = None
        self._add_tab = None
        self._delete_tab = None
        self._activate_tab = None
        self.init_com_object()

    def init_com_object(self) -> None:
        self.dispose()
        ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_TaskbarList),
            None,
            1,  # CLSCTX_INPROC_SERVER
            ctypes.byref(IID_ITaskbarList),
            ctypes.byref(ptr),
        )
        if hr != 0 or not ptr.value:
            raise OSError(f"CoCreateInstance(ITaskbarList) thất bại: 0x{hr & 0xFFFFFFFF:08X}")

        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        self._ptr = ptr
        self._release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        self._hr_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[3])
        self._add_tab = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.HWND)(vtbl[4])
        self._delete_tab = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.HWND)(vtbl[5])
        self._activate_tab = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.HWND)(vtbl[6])

        hr = self._hr_init(self._ptr)
        if hr != 0:
            self.dispose()
            raise OSError(f"ITaskbarList::HrInit thất bại: 0x{hr & 0xFFFFFFFF:08X}")

    def delete_tab(self, hwnd: int) -> bool:
        if not self._ptr.value or not self._delete_tab:
            return False
        return self._delete_tab(self._ptr, hwnd) == 0

    def add_tab(self, hwnd: int) -> bool:
        if not self._ptr.value or not self._add_tab:
            return False
        ok = self._add_tab(self._ptr, hwnd) == 0
        if ok and self._activate_tab and user32.GetForegroundWindow() == hwnd:
            self._activate_tab(self._ptr, hwnd)
        return ok

    def dispose(self) -> None:
        if self._ptr.value and self._release:
            self._release(self._ptr)
        self._ptr = ctypes.c_void_p()
        self._release = None
        self._hr_init = None
        self._add_tab = None
        self._delete_tab = None
        self._activate_tab = None


@dataclass(frozen=True)
class WindowInfo:
    """Metadata for an open application window."""

    hwnd: int
    title: str
    process_name: str
    pid: int
    class_name: str
    is_hidden: bool = False


def get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def get_process_info(hwnd: int) -> tuple[int, str]:
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return 0, "unknown"

    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return pid.value, f"PID {pid.value}"
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return pid.value, os.path.basename(buf.value)
        return pid.value, f"PID {pid.value}"
    finally:
        kernel32.CloseHandle(handle)


def is_alt_tab_window(hwnd: int) -> bool:
    """Return True if hwnd represents a standard open application window."""
    if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return False

    cloaked = wt.DWORD(0)
    if (
        dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        == 0
        and cloaked.value != 0
    ):
        return False

    ex_style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if ex_style & WS_EX_TOOLWINDOW:
        return False

    owner = user32.GetWindow(hwnd, GW_OWNER)
    if owner and not (ex_style & WS_EX_APPWINDOW):
        return False

    cls = get_window_class(hwnd)
    if cls in EXCLUDED_WINDOW_CLASSES:
        return False

    if user32.GetWindowTextLengthW(hwnd) <= 0:
        return False

    return True


def resolve_app_window(hwnd: int) -> int:
    """Resolve an HWND (e.g. foreground child/owned popup) to its top-level app window."""
    if not hwnd or not user32.IsWindow(hwnd):
        return 0
    root = user32.GetAncestor(hwnd, GA_ROOTOWNER)
    if root and is_alt_tab_window(root):
        return int(root)
    if is_alt_tab_window(hwnd):
        return int(hwnd)
    return 0


def get_foreground_app_window() -> tuple[int, int]:
    """Return (hwnd, pid) for the currently active top-level application window."""
    fg = user32.GetForegroundWindow()
    hwnd = resolve_app_window(int(fg) if fg else 0)
    if not hwnd:
        return 0, 0
    pid, _ = get_process_info(hwnd)
    return hwnd, pid


def is_alt_key_down() -> bool:
    """Return True if Alt key is currently held down."""
    return bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000)


def activate_window(hwnd: int) -> bool:
    """Bring hwnd to foreground and restore it if minimized."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)

    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid and target_tid != fg_tid:
            attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
        user32.BringWindowToTop(hwnd)
        return bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def enumerate_windows(
    hidden_hwnds: set[int] | None = None,
    exclude_pid: int | None = None,
    preserve_z_order: bool = False,
) -> list[WindowInfo]:
    """Enumerate visible top-level application windows."""
    hidden_set = hidden_hwnds or set()
    results: list[WindowInfo] = []
    wnd_enum_proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not is_alt_tab_window(hwnd):
            return True
        pid, proc_name = get_process_info(hwnd)
        if exclude_pid is not None and pid == exclude_pid:
            return True
        title = get_window_title(hwnd)
        if not title:
            return True
        results.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=title,
                process_name=proc_name,
                pid=pid,
                class_name=get_window_class(hwnd),
                is_hidden=int(hwnd) in hidden_set,
            )
        )
        return True

    user32.EnumWindows(wnd_enum_proc(_callback), 0)
    if not preserve_z_order:
        results.sort(key=lambda w: (not w.is_hidden, w.process_name.lower(), w.title.lower()))
    return results


class TaskbarController:
    """Manages ITaskbarList, global hotkeys, WinEvent hooks, and optional tray icon
    inside a dedicated STA Win32 message-loop thread.
    """

    HOTKEY_TARGET_ID = 1001
    HOTKEY_ACTIVE_ID = 1002
    HOTKEY_SELF_ID = 1003

    MENU_SHOW_UI = 2001
    MENU_RESTORE_ALL = 2002
    MENU_EXIT = 2003

    def __init__(
        self,
        on_toggle_target: Callable[[], None],
        on_toggle_active: Callable[[], None],
        on_toggle_self: Callable[[], None],
        on_state_changed: Callable[[str], None],
        on_tray_show_ui: Callable[[], None],
        on_tray_restore_all: Callable[[], None],
        on_tray_exit: Callable[[], None],
        on_alttab_step: Callable[[int], None] | None = None,
        on_alttab_commit: Callable[[], None] | None = None,
        on_alttab_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._on_toggle_target = on_toggle_target
        self._on_toggle_active = on_toggle_active
        self._on_toggle_self = on_toggle_self
        self._on_state_changed = on_state_changed
        self._on_tray_show_ui = on_tray_show_ui
        self._on_tray_restore_all = on_tray_restore_all
        self._on_tray_exit = on_tray_exit
        self._on_alttab_step = on_alttab_step
        self._on_alttab_commit = on_alttab_commit
        self._on_alttab_cancel = on_alttab_cancel

        self._hidden_hwnds: set[int] = set()
        self._pending_reassert: set[int] = set()
        self._self_hwnd: int = 0
        self._alt_tab_enabled = False
        self._switcher_active = False
        self._kb_hook: wt.HANDLE | None = None
        self._kb_hook_proc_ref: HOOKPROC | None = None
        self._lock = threading.Lock()
        self._cmd_queue: queue.Queue[tuple[Callable[[], object], threading.Event, list[object]]] = (
            queue.Queue()
        )

        self._ready_event = threading.Event()
        self._init_error: BaseException | None = None
        self._hwnd: int = 0
        self._taskbar: _TaskbarListCOM | None = None
        self._taskbar_created_msg: int = 0
        self._wndproc_ref: WNDPROC | None = None
        self._hook_refs: list[tuple[wt.HANDLE, WINEVENTPROC]] = []
        self._tray_added = False

        self._thread = threading.Thread(target=self._thread_main, name="Win32STA", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=5.0)
        if self._init_error is not None:
            raise RuntimeError(f"Không thể khởi tạo Win32 controller: {self._init_error}")

    @property
    def hidden_hwnds(self) -> set[int]:
        with self._lock:
            return set(self._hidden_hwnds)

    def _run_on_sta(self, fn: Callable[[], object]) -> object:
        if threading.current_thread() is self._thread:
            return fn()
        if not self._hwnd:
            raise RuntimeError("Win32 controller chưa sẵn sàng.")
        done = threading.Event()
        box: list[object] = []
        self._cmd_queue.put((fn, done, box))
        user32.PostMessageW(self._hwnd, WM_CMD_CALL, 0, 0)
        done.wait(timeout=5.0)
        if box and isinstance(box[0], BaseException):
            raise box[0]
        return box[0] if box else None

    def _thread_main(self) -> None:
        ole32.CoInitialize(None)
        try:
            self._taskbar = _TaskbarListCOM()
            self._taskbar_created_msg = user32.RegisterWindowMessageW("TaskbarCreated")
            self._create_message_window()
            self._install_win_event_hooks()
            user32.SetTimer(self._hwnd, TIMER_KEEPALIVE_ID, 1500, None)
        except BaseException as exc:
            self._init_error = exc
            self._ready_event.set()
            ole32.CoUninitialize()
            return

        self._ready_event.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self._cleanup_on_thread()
        ole32.CoUninitialize()

    def _create_message_window(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"TaskbarHideWin32Helper_{os.getpid()}"
        self._wndproc_ref = WNDPROC(self._wnd_proc)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        # Top-level invisible window (not HWND_MESSAGE) so it receives TaskbarCreated broadcasts
        hwnd = user32.CreateWindowExW(
            0,
            class_name,
            "TaskbarHideHelper",
            WS_OVERLAPPED,
            0,
            0,
            0,
            0,
            None,
            None,
            hinst,
            None,
        )
        if not hwnd:
            raise OSError("CreateWindowExW thất bại.")
        self._hwnd = int(hwnd)

    def _install_win_event_hooks(self) -> None:
        def _win_event_cb(
            _hook: int,
            event: int,
            hwnd: int,
            id_object: int,
            _id_child: int,
            _thread_id: int,
            _time: int,
        ) -> None:
            if not hwnd or id_object != OBJID_WINDOW:
                return
            with self._lock:
                if int(hwnd) not in self._hidden_hwnds:
                    return
                self._pending_reassert.add(int(hwnd))
            # Re-assert immediately and again shortly after Explorer processes focus/restore
            if self._taskbar:
                self._taskbar.delete_tab(int(hwnd))
            if self._hwnd:
                user32.SetTimer(self._hwnd, TIMER_REASSERT_ID, 120, None)

        cb = WINEVENTPROC(_win_event_cb)
        for event_min, event_max in (
            (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
            (EVENT_SYSTEM_MINIMIZEEND, EVENT_SYSTEM_MINIMIZEEND),
            (EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW),
            (EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_NAMECHANGE),
        ):
            hook = user32.SetWinEventHook(
                event_min, event_max, None, cb, 0, 0, WINEVENT_OUTOFCONTEXT
            )
            if hook:
                self._hook_refs.append((hook, cb))

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_CMD_CALL:
            while not self._cmd_queue.empty():
                fn, done, box = self._cmd_queue.get_nowait()
                try:
                    box.append(fn())
                except BaseException as exc:
                    box.append(exc)
                finally:
                    done.set()
            return 0

        if msg == WM_HOTKEY:
            if wparam == self.HOTKEY_TARGET_ID:
                self._on_toggle_target()
            elif wparam == self.HOTKEY_ACTIVE_ID:
                self._on_toggle_active()
            elif wparam == self.HOTKEY_SELF_ID:
                self._on_toggle_self()
            return 0

        if msg == WM_TIMER:
            if wparam == TIMER_REASSERT_ID:
                user32.KillTimer(hwnd, TIMER_REASSERT_ID)
                self._reassert_pending()
            elif wparam == TIMER_KEEPALIVE_ID:
                self._sync_hidden_windows()
            return 0

        if msg == WM_TRAY_ICON:
            if lparam == WM_LBUTTONDBLCLK:
                self._on_tray_show_ui()
            elif lparam == WM_RBUTTONUP:
                self._show_tray_menu()
            return 0

        if self._taskbar_created_msg and msg == self._taskbar_created_msg:
            if self._taskbar:
                try:
                    self._taskbar.init_com_object()
                    self._reapply_all_hidden()
                except OSError:
                    pass
            return 0

        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0

        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _reassert_pending(self) -> None:
        with self._lock:
            pending = list(self._pending_reassert)
            self._pending_reassert.clear()
            hidden = set(self._hidden_hwnds)
        if not self._taskbar:
            return
        for hwnd in pending:
            if hwnd in hidden and user32.IsWindow(hwnd):
                self._taskbar.delete_tab(hwnd)

    def _reapply_all_hidden(self) -> None:
        with self._lock:
            hidden = list(self._hidden_hwnds)
        if not self._taskbar:
            return
        for hwnd in hidden:
            if user32.IsWindow(hwnd):
                self._taskbar.delete_tab(hwnd)

    def _sync_hidden_windows(self) -> None:
        """Remove closed windows from tracking and keep hidden windows off Taskbar."""
        with self._lock:
            current = list(self._hidden_hwnds)
        removed = False
        for hwnd in current:
            if not user32.IsWindow(hwnd):
                with self._lock:
                    self._hidden_hwnds.discard(hwnd)
                removed = True
            elif self._taskbar:
                # Re-assert silently in case Explorer re-registered the tab
                self._taskbar.delete_tab(hwnd)
        if removed:
            self._on_state_changed("Một cửa sổ đã ẩn vừa đóng.")

    def _show_tray_menu(self) -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            user32.AppendMenuW(menu, MF_STRING, self.MENU_SHOW_UI, "Mở cửa sổ điều khiển")
            user32.AppendMenuW(
                menu, MF_STRING, self.MENU_RESTORE_ALL, "Hiện lại tất cả ứng dụng"
            )
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, self.MENU_EXIT, "Thoát (hiện lại tất cả)")

            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self._hwnd)
            cmd = user32.TrackPopupMenu(
                menu,
                TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x,
                pt.y,
                0,
                self._hwnd,
                None,
            )
            user32.PostMessageW(self._hwnd, 0, 0, 0)
            if cmd == self.MENU_SHOW_UI:
                self._on_tray_show_ui()
            elif cmd == self.MENU_RESTORE_ALL:
                self._on_tray_restore_all()
            elif cmd == self.MENU_EXIT:
                self._on_tray_exit()
        finally:
            user32.DestroyMenu(menu)

    def _cleanup_on_thread(self) -> None:
        self._uninstall_keyboard_hook()
        for hook, _cb in self._hook_refs:
            user32.UnhookWinEvent(hook)
        self._hook_refs.clear()

        if self._hwnd:
            user32.KillTimer(self._hwnd, TIMER_REASSERT_ID)
            user32.KillTimer(self._hwnd, TIMER_KEEPALIVE_ID)
            user32.UnregisterHotKey(self._hwnd, self.HOTKEY_TARGET_ID)
            user32.UnregisterHotKey(self._hwnd, self.HOTKEY_ACTIVE_ID)
            user32.UnregisterHotKey(self._hwnd, self.HOTKEY_SELF_ID)
            self._remove_tray_icon()

        if self._taskbar:
            with self._lock:
                to_restore = list(self._hidden_hwnds)
                self._hidden_hwnds.clear()
            for hwnd in to_restore:
                if user32.IsWindow(hwnd):
                    self._taskbar.add_tab(hwnd)
            self._taskbar.dispose()
            self._taskbar = None

    def _has_hidden_targets(self) -> bool:
        with self._lock:
            if not self._hidden_hwnds:
                return False
            if self._self_hwnd and self._hidden_hwnds == {self._self_hwnd}:
                return False
            return True

    def _install_keyboard_hook(self) -> None:
        if self._kb_hook is not None:
            return

        def _ll_kb_proc(n_code: int, wparam: int, lparam: int) -> int:
            if n_code == HC_ACTION and self._alt_tab_enabled:
                kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                is_keydown = wparam in (0x0100, 0x0104)
                is_keyup = wparam in (0x0101, 0x0105)

                if self._switcher_active:
                    if is_keyup and kb.vkCode in (VK_LMENU, VK_RMENU, VK_MENU):
                        self._switcher_active = False
                        if self._on_alttab_commit:
                            self._on_alttab_commit()
                        return user32.CallNextHookEx(self._kb_hook, n_code, wparam, lparam)
                    if is_keydown:
                        if kb.vkCode == VK_TAB:
                            shift = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                            if self._on_alttab_step:
                                self._on_alttab_step(-1 if shift else 1)
                            return 1
                        if kb.vkCode in (VK_LEFT, VK_UP):
                            if self._on_alttab_step:
                                self._on_alttab_step(-1)
                            return 1
                        if kb.vkCode in (VK_RIGHT, VK_DOWN):
                            if self._on_alttab_step:
                                self._on_alttab_step(1)
                            return 1
                        if kb.vkCode == VK_ESCAPE:
                            self._switcher_active = False
                            if self._on_alttab_cancel:
                                self._on_alttab_cancel()
                            return 1
                elif (
                    is_keydown
                    and kb.vkCode == VK_TAB
                    and (kb.flags & LLKHF_ALTDOWN)
                    and not (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                    and not (user32.GetAsyncKeyState(VK_LWIN) & 0x8000)
                    and not (user32.GetAsyncKeyState(VK_RWIN) & 0x8000)
                    and self._has_hidden_targets()
                ):
                    self._switcher_active = True
                    shift = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                    if self._on_alttab_step:
                        self._on_alttab_step(-1 if shift else 1)
                    return 1

            return user32.CallNextHookEx(self._kb_hook, n_code, wparam, lparam)

        self._kb_hook_proc_ref = HOOKPROC(_ll_kb_proc)
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_hook_proc_ref, None, 0)
        if hook:
            self._kb_hook = hook

    def _uninstall_keyboard_hook(self) -> None:
        self._switcher_active = False
        if self._kb_hook is not None:
            user32.UnhookWindowsHookEx(self._kb_hook)
            self._kb_hook = None
            self._kb_hook_proc_ref = None

    def set_self_hwnd(self, hwnd: int) -> None:
        with self._lock:
            self._self_hwnd = int(hwnd)

    def set_switcher_active(self, active: bool) -> None:
        self._switcher_active = bool(active)

    def set_alt_tab_enabled(self, enabled: bool) -> bool:
        """Enable or disable Alt+Tab hook when hidden target windows exist."""

        def _do() -> bool:
            self._alt_tab_enabled = bool(enabled)
            if self._alt_tab_enabled:
                self._install_keyboard_hook()
                return self._kb_hook is not None
            self._uninstall_keyboard_hook()
            return True

        return bool(self._run_on_sta(_do))

    def activate_window_and_keep_hidden(self, hwnd: int) -> bool:
        """Activate a window on the calling thread and keep it hidden from Taskbar."""
        ok = activate_window(hwnd)
        with self._lock:
            is_hidden = int(hwnd) in self._hidden_hwnds
        if is_hidden and user32.IsWindow(hwnd):
            self.hide_from_taskbar(hwnd)
        return ok

    def hide_from_taskbar(self, hwnd: int) -> bool:
        def _do() -> bool:
            if not user32.IsWindow(hwnd):
                return False
            if not self._taskbar:
                return False
            ok = self._taskbar.delete_tab(hwnd)
            if ok:
                with self._lock:
                    self._hidden_hwnds.add(int(hwnd))
            return ok

        return bool(self._run_on_sta(_do))

    def show_on_taskbar(self, hwnd: int) -> bool:
        def _do() -> bool:
            with self._lock:
                self._hidden_hwnds.discard(int(hwnd))
                self._pending_reassert.discard(int(hwnd))
            if not user32.IsWindow(hwnd) or not self._taskbar:
                return False
            return self._taskbar.add_tab(hwnd)

        return bool(self._run_on_sta(_do))

    def toggle_window(self, hwnd: int) -> tuple[bool, bool]:
        """Toggle Taskbar visibility for hwnd. Returns (success, is_now_hidden)."""
        with self._lock:
            currently_hidden = int(hwnd) in self._hidden_hwnds
        if currently_hidden:
            return self.show_on_taskbar(hwnd), False
        return self.hide_from_taskbar(hwnd), True

    def restore_all(self) -> int:
        def _do() -> int:
            with self._lock:
                hwnds = list(self._hidden_hwnds)
                self._hidden_hwnds.clear()
                self._pending_reassert.clear()
            restored = 0
            if self._taskbar:
                for hwnd in hwnds:
                    if user32.IsWindow(hwnd) and self._taskbar.add_tab(hwnd):
                        restored += 1
            return restored

        res = self._run_on_sta(_do)
        return int(res) if res is not None else 0

    def register_hotkeys(
        self,
        target_hk: HotkeySpec,
        active_hk: HotkeySpec,
        self_hk: HotkeySpec | None = None,
    ) -> tuple[bool, str]:
        """Register (or update) global hotkeys. Returns (ok, error_message)."""

        def _do() -> tuple[bool, str]:
            user32.UnregisterHotKey(self._hwnd, self.HOTKEY_TARGET_ID)
            user32.UnregisterHotKey(self._hwnd, self.HOTKEY_ACTIVE_ID)
            user32.UnregisterHotKey(self._hwnd, self.HOTKEY_SELF_ID)

            specs: list[tuple[int, HotkeySpec]] = [
                (self.HOTKEY_TARGET_ID, target_hk),
                (self.HOTKEY_ACTIVE_ID, active_hk),
            ]
            if self_hk is not None:
                specs.append((self.HOTKEY_SELF_ID, self_hk))

            seen: set[HotkeySpec] = set()
            for hk_id, hk in specs:
                if hk in seen:
                    continue
                seen.add(hk)
                ok = user32.RegisterHotKey(
                    self._hwnd,
                    hk_id,
                    hk.modifiers | MOD_NOREPEAT,
                    hk.vk,
                )
                if not ok:
                    return (
                        False,
                        f"Phím tắt '{hk.format()}' đang được ứng dụng khác sử dụng.",
                    )
            return True, ""

        result = self._run_on_sta(_do)
        return result  # type: ignore[return-value]

    def set_tray_icon(self, visible: bool, tooltip: str = "Ẩn biểu tượng Taskbar") -> None:
        def _do() -> None:
            if visible:
                self._add_or_update_tray_icon(tooltip)
            else:
                self._remove_tray_icon()

        self._run_on_sta(_do)

    def _add_or_update_tray_icon(self, tooltip: str) -> None:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY_ICON
        nid.hIcon = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
        nid.szTip = tooltip[:127]
        action = NIM_MODIFY if self._tray_added else NIM_ADD
        if shell32.Shell_NotifyIconW(action, ctypes.byref(nid)):
            self._tray_added = True

    def _remove_tray_icon(self) -> None:
        if not self._tray_added:
            return
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        self._tray_added = False

    def shutdown(self) -> None:
        if not self._hwnd:
            return
        try:
            self.restore_all()
        except RuntimeError:
            pass
        user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
        self._thread.join(timeout=2.0)
