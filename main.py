"""Taskbar Hider for Windows 11.

Cho phép chọn một cửa sổ ứng dụng đang mở và nhấn phím tắt toàn cục để ẩn
biểu tượng khỏi Taskbar trong khi ứng dụng vẫn chạy bình thường (Wi-Fi, tải file,
tiến trình nền không bị ảnh hưởng). Alt + Tab gốc chỉ hiển thị các ứng dụng đang hiện;
nhấn Alt + 1 để chuyển thẳng qua cửa sổ đang ẩn và nhấn Alt + 1 lần nữa để quay lại.
"""

from __future__ import annotations

import ctypes
import json
import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from hotkey_utils import (
    DEFAULT_ACTIVE_HOTKEY,
    DEFAULT_SELF_HOTKEY,
    DEFAULT_SWITCH_HOTKEY,
    DEFAULT_TARGET_HOTKEY,
    KEY_OPTIONS,
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    VK_TO_NAME,
    HotkeySpec,
)
from win32_helper import (
    TaskbarController,
    WindowInfo,
    activate_window,
    enumerate_windows,
    get_foreground_app_window,
    get_window_title,
    resolve_app_window,
    user32,
)

CONFIG_PATH = Path(__file__).resolve().with_name("config.json")


def enable_dpi_awareness() -> None:
    """Enable crisp rendering on high-DPI Windows 11 displays."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


class HotkeyDialog(tk.Toplevel):
    """Modal dialog for changing global hotkeys."""

    def __init__(
        self,
        parent: tk.Tk,
        target_hk: HotkeySpec,
        active_hk: HotkeySpec,
        switch_hk: HotkeySpec,
        self_hk: HotkeySpec,
    ) -> None:
        super().__init__(parent)
        self.title("Cài đặt phím tắt toàn cục")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.result: tuple[HotkeySpec, HotkeySpec, HotkeySpec, HotkeySpec] | None = None

        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)

        self._target_vars = self._build_hotkey_row(
            frame,
            row=0,
            label="Phím tắt 1 — Ẩn/Hiện cửa sổ đã chọn:",
            hk=target_hk,
        )
        self._active_vars = self._build_hotkey_row(
            frame,
            row=2,
            label="Phím tắt 2 — Ẩn/Hiện cửa sổ đang active:",
            hk=active_hk,
        )
        self._switch_vars = self._build_hotkey_row(
            frame,
            row=4,
            label="Phím tắt 3 — Chuyển qua cửa sổ ẩn / Quay lại:",
            hk=switch_hk,
        )
        self._self_vars = self._build_hotkey_row(
            frame,
            row=6,
            label="Phím tắt 4 — Ẩn/Hiện cửa sổ công cụ này:",
            hk=self_hk,
        )

        ttk.Label(
            frame,
            text="Lưu ý: Mỗi phím tắt cần chọn ít nhất một phím bổ trợ (Ctrl, Alt, Shift hoặc Win).",
            foreground="#555555",
        ).grid(row=8, column=0, columnspan=5, sticky="w", pady=(8, 12))

        btns = ttk.Frame(frame)
        btns.grid(row=9, column=0, columnspan=5, sticky="e")
        ttk.Button(btns, text="Hủy", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(btns, text="Lưu phím tắt", command=self._on_save).pack(side="right")

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _build_hotkey_row(
        self, parent: ttk.Frame, row: int, label: str, hk: HotkeySpec
    ) -> tuple[tk.BooleanVar, tk.BooleanVar, tk.BooleanVar, tk.BooleanVar, tk.StringVar]:
        ttk.Label(parent, text=label, font=("Segoe UI", 9, "bold")).grid(
            row=row, column=0, columnspan=5, sticky="w", pady=(4, 4)
        )
        v_ctrl = tk.BooleanVar(value=bool(hk.modifiers & MOD_CONTROL))
        v_alt = tk.BooleanVar(value=bool(hk.modifiers & MOD_ALT))
        v_shift = tk.BooleanVar(value=bool(hk.modifiers & MOD_SHIFT))
        v_win = tk.BooleanVar(value=bool(hk.modifiers & MOD_WIN))
        v_key = tk.StringVar(value=VK_TO_NAME.get(hk.vk, "H"))

        ttk.Checkbutton(parent, text="Ctrl", variable=v_ctrl).grid(
            row=row + 1, column=0, sticky="w", padx=(0, 6), pady=(0, 8)
        )
        ttk.Checkbutton(parent, text="Alt", variable=v_alt).grid(
            row=row + 1, column=1, sticky="w", padx=(0, 6), pady=(0, 8)
        )
        ttk.Checkbutton(parent, text="Shift", variable=v_shift).grid(
            row=row + 1, column=2, sticky="w", padx=(0, 6), pady=(0, 8)
        )
        ttk.Checkbutton(parent, text="Win", variable=v_win).grid(
            row=row + 1, column=3, sticky="w", padx=(0, 10), pady=(0, 8)
        )
        combo = ttk.Combobox(
            parent,
            textvariable=v_key,
            values=list(KEY_OPTIONS.keys()),
            state="readonly",
            width=10,
        )
        combo.grid(row=row + 1, column=4, sticky="w", pady=(0, 8))
        return v_ctrl, v_alt, v_shift, v_win, v_key

    def _collect(
        self, vars_tuple: tuple[tk.BooleanVar, tk.BooleanVar, tk.BooleanVar, tk.BooleanVar, tk.StringVar]
    ) -> HotkeySpec | None:
        v_ctrl, v_alt, v_shift, v_win, v_key = vars_tuple
        mods = 0
        if v_ctrl.get():
            mods |= MOD_CONTROL
        if v_alt.get():
            mods |= MOD_ALT
        if v_shift.get():
            mods |= MOD_SHIFT
        if v_win.get():
            mods |= MOD_WIN
        if mods == 0:
            return None
        vk = KEY_OPTIONS.get(v_key.get())
        if vk is None:
            return None
        return HotkeySpec(modifiers=mods, vk=vk)

    def _on_save(self) -> None:
        hk1 = self._collect(self._target_vars)
        hk2 = self._collect(self._active_vars)
        hk3 = self._collect(self._switch_vars)
        hk4 = self._collect(self._self_vars)
        if hk1 is None or hk2 is None or hk3 is None or hk4 is None:
            messagebox.showwarning(
                "Phím tắt không hợp lệ",
                "Mỗi phím tắt cần chọn ít nhất một phím bổ trợ (Ctrl / Alt / Shift / Win).",
                parent=self,
            )
            return
        if len({hk1, hk2, hk3, hk4}) < 4:
            messagebox.showwarning(
                "Trùng phím tắt",
                "Cả 4 phím tắt phải khác nhau.",
                parent=self,
            )
            return
        self.result = (hk1, hk2, hk3, hk4)
        self.destroy()


class TaskbarHiderApp:
    """Main Tkinter GUI application."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Ẩn Biểu Tượng Taskbar — Windows 11")
        self.root.geometry("880x620")
        self.root.minsize(780, 540)

        self._pid = os.getpid()
        self._windows: list[WindowInfo] = []
        self._target_hwnd: int = 0
        self._last_hidden_hwnd: int = 0
        self._return_hwnd: int = 0
        self._self_hwnd: int = 0
        self._is_closing = False
        self._is_withdrawn = False

        (
            self.target_hk,
            self.active_hk,
            self.switch_hk,
            self.self_hk,
            hide_self_tb,
            show_tray_on_hide,
        ) = self._load_config()

        self.hide_self_taskbar_var = tk.BooleanVar(value=hide_self_tb)
        self.show_tray_var = tk.BooleanVar(value=show_tray_on_hide)

        self.controller = TaskbarController(
            on_toggle_target=lambda: self.root.after(0, self.toggle_target_window),
            on_toggle_active=lambda: self.root.after(0, self.toggle_active_window),
            on_toggle_self=lambda: self.root.after(0, self.toggle_self_visibility),
            on_quick_switch=lambda: self.root.after(0, self.quick_switch_hidden_window),
            on_state_changed=lambda msg: self.root.after(0, lambda: self._on_async_refresh(msg)),
            on_tray_show_ui=lambda: self.root.after(0, self.restore_from_tray),
            on_tray_restore_all=lambda: self.root.after(0, self.restore_all_windows),
            on_tray_exit=lambda: self.root.after(0, self.on_exit),
        )

        self._build_ui()
        self._apply_hotkeys(
            self.target_hk,
            self.active_hk,
            self.switch_hk,
            self.self_hk,
            save=False,
            show_error_dialog=False,
        )
        self.refresh_windows()

        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)
        self.root.bind("<Unmap>", self._on_minimize_event)
        self.root.after(80, self._sync_self_taskbar_visibility)

    def _load_config(self) -> tuple[HotkeySpec, HotkeySpec, HotkeySpec, HotkeySpec, bool, bool]:
        defaults = (
            DEFAULT_TARGET_HOTKEY,
            DEFAULT_ACTIVE_HOTKEY,
            DEFAULT_SWITCH_HOTKEY,
            DEFAULT_SELF_HOTKEY,
            True,
            False,
        )
        if not CONFIG_PATH.exists():
            return defaults
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            hk1 = HotkeySpec.from_dict(data.get("target_hotkey", {}), DEFAULT_TARGET_HOTKEY)
            hk2 = HotkeySpec.from_dict(data.get("active_hotkey", {}), DEFAULT_ACTIVE_HOTKEY)
            hk3 = HotkeySpec.from_dict(data.get("switch_hotkey", {}), DEFAULT_SWITCH_HOTKEY)
            hk4 = HotkeySpec.from_dict(data.get("self_hotkey", {}), DEFAULT_SELF_HOTKEY)
            if len({hk1, hk2, hk3, hk4}) < 4:
                hk1, hk2, hk3, hk4 = (
                    DEFAULT_TARGET_HOTKEY,
                    DEFAULT_ACTIVE_HOTKEY,
                    DEFAULT_SWITCH_HOTKEY,
                    DEFAULT_SELF_HOTKEY,
                )
            hide_self_tb = bool(data.get("hide_self_taskbar", True))
            show_tray = bool(data.get("show_tray_on_hide", False))
            return hk1, hk2, hk3, hk4, hide_self_tb, show_tray
        except (OSError, ValueError, TypeError):
            return defaults

    def _save_config(self) -> None:
        payload = {
            "target_hotkey": self.target_hk.to_dict(),
            "active_hotkey": self.active_hk.to_dict(),
            "switch_hotkey": self.switch_hk.to_dict(),
            "self_hotkey": self.self_hk.to_dict(),
            "hide_self_taskbar": bool(self.hide_self_taskbar_var.get()),
            "show_tray_on_hide": bool(self.show_tray_var.get()),
        }
        try:
            CONFIG_PATH.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def _build_ui(self) -> None:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")

        container = ttk.Frame(self.root, padding=14)
        container.pack(fill="both", expand=True)

        # Header info
        header = ttk.LabelFrame(container, text="Thông tin hoạt động", padding=10)
        header.pack(fill="x", pady=(0, 10))

        ttk.Label(
            header,
            text=(
                "• Ẩn biểu tượng ứng dụng khỏi Taskbar và Alt + Tab Windows (Alt + Tab chỉ hiển thị các ứng dụng đang hiện).\n"
                "• Nhấn Alt + 1 để nhảy thẳng qua cửa sổ đang ẩn, và nhấn Alt + 1 lần nữa để quay về ứng dụng trước đó.\n"
                "• Ứng dụng đang ẩn vẫn chạy bình thường (Wi-Fi, tải file, tiến trình nền không bị ảnh hưởng)."
            ),
            justify="left",
            wraplength=820,
        ).pack(anchor="w")

        # Target & Hotkey bar
        control_box = ttk.LabelFrame(container, text="Cửa sổ mục tiêu & Phím tắt", padding=10)
        control_box.pack(fill="x", pady=(0, 10))

        self.target_var = tk.StringVar(value="Chưa chọn cửa sổ mục tiêu (hãy chọn ở danh sách bên dưới)")
        ttk.Label(
            control_box,
            textvariable=self.target_var,
            font=("Segoe UI", 9, "bold"),
            wraplength=820,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

        self.hotkey_info_var = tk.StringVar()
        ttk.Label(
            control_box,
            textvariable=self.hotkey_info_var,
            foreground="#0B57D0",
            justify="left",
        ).grid(row=1, column=0, sticky="w")

        ttk.Button(control_box, text="Đổi phím tắt...", command=self.open_hotkey_dialog).grid(
            row=1, column=1, sticky="ne", padx=(12, 0)
        )

        stealth_row = ttk.Frame(control_box)
        stealth_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Checkbutton(
            stealth_row,
            text="Ẩn icon công cụ này khỏi Taskbar (bỏ icon lông vũ)",
            variable=self.hide_self_taskbar_var,
            command=self._on_stealth_option_changed,
        ).pack(side="left")
        ttk.Checkbutton(
            stealth_row,
            text="Hiện icon System Tray khi ẩn vào nền",
            variable=self.show_tray_var,
            command=self._save_config,
        ).pack(side="left", padx=(14, 0))

        control_box.columnconfigure(0, weight=1)

        # Filter & Refresh bar
        filter_bar = ttk.Frame(container)
        filter_bar.pack(fill="x", pady=(0, 6))

        ttk.Label(filter_bar, text="Tìm nhanh:").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._render_tree())
        search_entry = ttk.Entry(filter_bar, textvariable=self.search_var, width=28)
        search_entry.pack(side="left", padx=(6, 10))

        ttk.Button(filter_bar, text="Làm mới danh sách", command=self.refresh_windows).pack(
            side="left"
        )
        ttk.Label(
            filter_bar,
            text="Click: chọn mục tiêu • Double-click: ẩn/hiện ngay",
            foreground="#666666",
        ).pack(side="right")

        # Window list Treeview
        tree_frame = ttk.Frame(container)
        tree_frame.pack(fill="both", expand=True)

        columns = ("status", "process", "title", "hwnd")
        self.tree = ttk.Treeview(
            tree_frame, columns=columns, show="headings", selectmode="browse"
        )
        self.tree.heading("status", text="Trạng thái Taskbar")
        self.tree.heading("process", text="Ứng dụng")
        self.tree.heading("title", text="Tiêu đề cửa sổ")
        self.tree.heading("hwnd", text="HWND")

        self.tree.column("status", width=135, anchor="center", stretch=False)
        self.tree.column("process", width=145, anchor="w", stretch=False)
        self.tree.column("title", width=440, anchor="w", stretch=True)
        self.tree.column("hwnd", width=95, anchor="center", stretch=False)

        self.tree.tag_configure("hidden", background="#FFF4E5", foreground="#9A3412")
        self.tree.tag_configure("target", font=("Segoe UI", 9, "bold"))

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_double_click)

        # Bottom action buttons
        actions = ttk.Frame(container)
        actions.pack(fill="x", pady=(10, 6))

        ttk.Button(
            actions,
            text="Ẩn / Hiện cửa sổ đang chọn",
            command=self.toggle_selected_in_list,
        ).pack(side="left")
        ttk.Button(
            actions,
            text="Chuyển qua / Quay lại",
            command=self.quick_switch_hidden_window,
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            actions,
            text="Hiện lại tất cả đã ẩn",
            command=self.restore_all_windows,
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            actions,
            text="Ẩn cửa sổ công cụ này (vào nền)",
            command=self.hide_to_background,
        ).pack(side="right")

        # Status bar
        self.status_var = tk.StringVar(value="Sẵn sàng. Hãy chọn một cửa sổ ứng dụng.")
        ttk.Label(
            container,
            textvariable=self.status_var,
            relief="sunken",
            anchor="w",
            padding=(8, 4),
        ).pack(fill="x")

    def _get_self_hwnd(self) -> int:
        self.root.update_idletasks()
        hwnd = int(user32.GetParent(self.root.winfo_id()) or self.root.winfo_id())
        self._self_hwnd = hwnd
        self.controller.set_self_hwnd(hwnd)
        return hwnd

    def _sync_self_taskbar_visibility(self) -> None:
        if self._is_closing or self._is_withdrawn:
            return
        hwnd = self._get_self_hwnd()
        if not hwnd:
            return
        if self.hide_self_taskbar_var.get():
            self.controller.hide_from_taskbar(hwnd)
        else:
            self.controller.show_on_taskbar(hwnd)

    def _on_stealth_option_changed(self) -> None:
        self._save_config()
        self._sync_self_taskbar_visibility()
        if self.hide_self_taskbar_var.get():
            self._set_status("Đã ẩn biểu tượng của công cụ này khỏi Taskbar.")
        else:
            self._set_status("Đã hiện lại biểu tượng của công cụ này trên Taskbar.")

    def _update_hotkey_label(self) -> None:
        self.hotkey_info_var.set(
            f"• Ẩn/Hiện cửa sổ chọn: [{self.target_hk.format()}]   "
            f"• Ẩn/Hiện cửa sổ active: [{self.active_hk.format()}]\n"
            f"• Chuyển qua cửa sổ ẩn / Quay lại: [{self.switch_hk.format()}]   "
            f"• Ẩn/Hiện công cụ: [{self.self_hk.format()}]"
        )

    def _apply_hotkeys(
        self,
        target_hk: HotkeySpec,
        active_hk: HotkeySpec,
        switch_hk: HotkeySpec,
        self_hk: HotkeySpec,
        save: bool = True,
        show_error_dialog: bool = True,
    ) -> bool:
        ok, err = self.controller.register_hotkeys(
            target_hk, active_hk, self_hk=self_hk, switch_hk=switch_hk
        )
        if not ok:
            if save:
                self.controller.register_hotkeys(
                    self.target_hk,
                    self.active_hk,
                    self_hk=self.self_hk,
                    switch_hk=self.switch_hk,
                )
            else:
                self.target_hk = target_hk
                self.active_hk = active_hk
                self.switch_hk = switch_hk
                self.self_hk = self_hk
                self._update_hotkey_label()
            if show_error_dialog:
                messagebox.showerror("Không thể đăng ký phím tắt", err, parent=self.root)
            else:
                self._set_status(f"Cảnh báo: {err} Hãy bấm 'Đổi phím tắt...' để chọn tổ hợp khác.")
            return False
        self.target_hk = target_hk
        self.active_hk = active_hk
        self.switch_hk = switch_hk
        self.self_hk = self_hk
        self._update_hotkey_label()
        if save:
            self._save_config()
        return True

    def open_hotkey_dialog(self) -> None:
        dlg = HotkeyDialog(
            self.root, self.target_hk, self.active_hk, self.switch_hk, self.self_hk
        )
        self.root.wait_window(dlg)
        if dlg.result is not None:
            hk1, hk2, hk3, hk4 = dlg.result
            if self._apply_hotkeys(hk1, hk2, hk3, hk4, save=True):
                self._set_status(
                    f"Đã cập nhật phím tắt: [{hk1.format()}], [{hk2.format()}], "
                    f"[{hk3.format()}], [{hk4.format()}]."
                )

    def refresh_windows(self) -> None:
        hidden = self.controller.hidden_hwnds
        self._windows = enumerate_windows(hidden_hwnds=hidden, exclude_pid=self._pid)
        if self._target_hwnd and not any(w.hwnd == self._target_hwnd for w in self._windows):
            self._target_hwnd = 0
        self._update_target_banner()
        self._render_tree()

    def _render_tree(self) -> None:
        query = self.search_var.get().strip().lower()
        selected_iid = str(self._target_hwnd) if self._target_hwnd else ""

        for item in self.tree.get_children():
            self.tree.delete(item)

        for win in self._windows:
            if query and query not in win.title.lower() and query not in win.process_name.lower():
                continue
            status = "Đang ẩn Taskbar" if win.is_hidden else "Đang hiện"
            tags: list[str] = []
            if win.is_hidden:
                tags.append("hidden")
            if win.hwnd == self._target_hwnd:
                tags.append("target")
            self.tree.insert(
                "",
                "end",
                iid=str(win.hwnd),
                values=(status, win.process_name, win.title, f"0x{win.hwnd:X}"),
                tags=tuple(tags),
            )

        if selected_iid and self.tree.exists(selected_iid):
            self.tree.selection_set(selected_iid)

    def _update_target_banner(self) -> None:
        if not self._target_hwnd:
            self.target_var.set("Mục tiêu: Chưa chọn (click một cửa sổ bên dưới để gắn phím tắt)")
            return
        hidden = self.controller.hidden_hwnds
        state = "ĐANG ẨN KHỎI TASKBAR" if self._target_hwnd in hidden else "Đang hiện trên Taskbar"
        title = get_window_title(self._target_hwnd) or "(Không có tiêu đề)"
        self.target_var.set(f"Mục tiêu [{state}]: {title} (0x{self._target_hwnd:X})")

    def _on_tree_select(self, _event: tk.Event[ttk.Treeview]) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        try:
            self._target_hwnd = int(sel[0])
        except ValueError:
            return
        self._update_target_banner()

    def _on_tree_double_click(self, _event: tk.Event[ttk.Treeview]) -> None:
        self.toggle_selected_in_list()

    def toggle_selected_in_list(self) -> None:
        sel = self.tree.selection()
        if sel:
            self._target_hwnd = int(sel[0])
        if not self._target_hwnd:
            self._set_status("Vui lòng chọn một cửa sổ trong danh sách trước.")
            return
        self._toggle_hwnd(self._target_hwnd)

    def toggle_target_window(self) -> None:
        if not self._target_hwnd:
            self._set_status("Chưa có cửa sổ mục tiêu. Hãy mở app và chọn một cửa sổ.")
            return
        self._toggle_hwnd(self._target_hwnd)

    def toggle_active_window(self) -> None:
        hwnd, pid = get_foreground_app_window()
        if not hwnd:
            self._set_status("Không xác định được cửa sổ đang active để ẩn/hiện.")
            return
        if pid == self._pid:
            self._set_status("Đây là cửa sổ công cụ; hãy chọn cửa sổ ứng dụng khác.")
            return
        self._target_hwnd = hwnd
        self._toggle_hwnd(hwnd)

    def _toggle_hwnd(self, hwnd: int) -> None:
        title = get_window_title(hwnd) or f"0x{hwnd:X}"
        ok, is_hidden = self.controller.toggle_window(hwnd)
        if not ok:
            self._set_status(f"Không thể thay đổi trạng thái cửa sổ '{title}' (có thể đã đóng).")
            self.refresh_windows()
            return
        if is_hidden:
            self._last_hidden_hwnd = hwnd
            self._set_status(
                f"Đã ẨN '{title}' khỏi Taskbar & Alt + Tab. Nhấn [{self.switch_hk.format()}] để chuyển qua/quay lại."
            )
        else:
            self._set_status(f"Đã HIỆN LẠI '{title}' trên Taskbar.")
        self.refresh_windows()

    def _resolve_switch_target(self) -> int:
        hidden_targets = [
            h
            for h in self.controller.hidden_hwnds
            if h != self._self_hwnd and user32.IsWindow(h)
        ]
        if self._target_hwnd and self._target_hwnd in hidden_targets:
            return self._target_hwnd
        if self._last_hidden_hwnd and self._last_hidden_hwnd in hidden_targets:
            return self._last_hidden_hwnd
        if hidden_targets:
            return hidden_targets[0]
        if self._target_hwnd and user32.IsWindow(self._target_hwnd):
            return self._target_hwnd
        return 0

    def quick_switch_hidden_window(self) -> None:
        """Jump straight to the hidden/target window, or return to the previous window."""
        target = self._resolve_switch_target()
        if not target:
            self._set_status("Chưa có cửa sổ mục tiêu hoặc cửa sổ đang ẩn để chuyển qua.")
            return

        fg_raw = user32.GetForegroundWindow()
        fg_int = int(fg_raw) if fg_raw else 0
        fg_app = resolve_app_window(fg_int) if fg_int else 0
        current = fg_app or fg_int

        if current == target:
            # Currently focused on the hidden/target window -> switch back to previous visible app
            ret = self._return_hwnd
            if (
                not ret
                or ret == target
                or ret == self._self_hwnd
                or not user32.IsWindow(ret)
            ):
                visible_apps = enumerate_windows(
                    hidden_hwnds=self.controller.hidden_hwnds,
                    exclude_pid=self._pid,
                    preserve_z_order=True,
                )
                ret = next(
                    (w.hwnd for w in visible_apps if w.hwnd != target and not w.is_hidden),
                    0,
                )
            if not ret:
                self._set_status("Không tìm thấy cửa sổ đang hiện nào khác để quay về.")
                return
            activate_window(ret)
            self._set_status(f"Đã quay lại '{get_window_title(ret) or hex(ret)}'.")
        else:
            # Remember where we came from (if it's a normal other window) and jump to target
            if current and current != self._self_hwnd and user32.IsWindow(current):
                self._return_hwnd = current
            self.controller.activate_window_and_keep_hidden(target)
            self._set_status(
                f"Đã chuyển qua '{get_window_title(target) or hex(target)}' (vẫn ẩn khỏi Taskbar)."
            )

    def restore_all_windows(self) -> None:
        hidden_targets = [
            hwnd for hwnd in self.controller.hidden_hwnds if hwnd != self._self_hwnd
        ]
        restored = 0
        for hwnd in hidden_targets:
            if self.controller.show_on_taskbar(hwnd):
                restored += 1
        self._sync_self_taskbar_visibility()
        self.refresh_windows()
        if restored > 0:
            self._set_status(f"Đã hiện lại {restored} cửa sổ lên Taskbar.")
        else:
            self._set_status("Không có cửa sổ nào đang bị ẩn.")

    def _on_async_refresh(self, message: str) -> None:
        self._set_status(message)
        self.refresh_windows()

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _on_minimize_event(self, event: tk.Event[tk.Tk]) -> None:
        if (
            event.widget is self.root
            and not self._is_closing
            and not self._is_withdrawn
            and self.root.state() == "iconic"
        ):
            self.root.after(10, self.hide_to_background)

    def toggle_self_visibility(self) -> None:
        if self._is_withdrawn:
            self.restore_from_tray()
        else:
            self.hide_to_background()

    def hide_to_background(self) -> None:
        if self._is_closing:
            return
        self._is_withdrawn = True
        if self.show_tray_var.get():
            self.controller.set_tray_icon(
                True,
                f"Ẩn biểu tượng Taskbar | Mở lại: {self.self_hk.format()}",
            )
        else:
            self.controller.set_tray_icon(False)
        self.root.withdraw()

    def restore_from_tray(self) -> None:
        self._is_withdrawn = False
        self.controller.set_tray_icon(False)
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()
        self.root.after(50, self._sync_self_taskbar_visibility)
        self.refresh_windows()

    def on_exit(self) -> None:
        if self._is_closing:
            return
        self._is_closing = True
        self.controller.shutdown()
        self.root.destroy()


def main() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    TaskbarHiderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
