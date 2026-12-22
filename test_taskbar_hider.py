"""Automated tests for hotkey_utils and win32_helper."""

from __future__ import annotations

import tkinter as tk
import unittest

from hotkey_utils import (
    DEFAULT_ACTIVE_HOTKEY,
    DEFAULT_SELF_HOTKEY,
    DEFAULT_TARGET_HOTKEY,
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    HotkeySpec,
)
from win32_helper import (
    TaskbarController,
    enumerate_windows,
    get_foreground_app_window,
    is_alt_tab_window,
    user32,
)


class TestHotkeyUtils(unittest.TestCase):
    def test_format_and_roundtrip(self) -> None:
        hk = HotkeySpec(modifiers=MOD_CONTROL | MOD_ALT, vk=ord("H"))
        self.assertEqual(hk.format(), "Ctrl + Alt + H")
        restored = HotkeySpec.from_dict(hk.to_dict(), DEFAULT_ACTIVE_HOTKEY)
        self.assertEqual(restored, hk)

    def test_invalid_dict_falls_back(self) -> None:
        fallback = HotkeySpec(modifiers=MOD_CONTROL | MOD_SHIFT, vk=ord("K"))
        self.assertEqual(HotkeySpec.from_dict({"modifiers": 0, "vk": ord("H")}, fallback), fallback)
        self.assertEqual(HotkeySpec.from_dict({"modifiers": MOD_ALT, "vk": 9999}, fallback), fallback)


class TestWin32TaskbarController(unittest.TestCase):
    def test_enumerate_and_toggle_window(self) -> None:
        root = tk.Tk()
        root.title("TestTaskbarHiderWindow")
        root.geometry("240x120+40+40")
        root.update_idletasks()
        root.update()
        hwnd = int(user32.GetParent(root.winfo_id()) or root.winfo_id())

        controller = TaskbarController(
            on_toggle_target=lambda: None,
            on_toggle_active=lambda: None,
            on_toggle_self=lambda: None,
            on_state_changed=lambda _msg: None,
            on_tray_show_ui=lambda: None,
            on_tray_restore_all=lambda: None,
            on_tray_exit=lambda: None,
        )
        try:
            ok, err = controller.register_hotkeys(
                DEFAULT_TARGET_HOTKEY, DEFAULT_ACTIVE_HOTKEY, DEFAULT_SELF_HOTKEY
            )
            # Even if another process holds Ctrl+Alt+H, register_hotkeys should return cleanly
            self.assertIsInstance(ok, bool)
            self.assertIsInstance(err, str)

            windows = enumerate_windows()
            self.assertTrue(any(w.hwnd == hwnd for w in windows))
            self.assertTrue(is_alt_tab_window(hwnd))

            # Hide from Taskbar -> window MUST remain visible & eligible for Alt+Tab
            toggled_ok, is_hidden = controller.toggle_window(hwnd)
            self.assertTrue(toggled_ok)
            self.assertTrue(is_hidden)
            self.assertIn(hwnd, controller.hidden_hwnds)
            self.assertTrue(bool(user32.IsWindowVisible(hwnd)))
            self.assertTrue(is_alt_tab_window(hwnd))

            # Toggle again -> restored to Taskbar
            toggled_ok2, is_hidden2 = controller.toggle_window(hwnd)
            self.assertTrue(toggled_ok2)
            self.assertFalse(is_hidden2)
            self.assertNotIn(hwnd, controller.hidden_hwnds)
            self.assertTrue(is_alt_tab_window(hwnd))

            # Hide then restore_all
            self.assertTrue(controller.hide_from_taskbar(hwnd))
            self.assertTrue(controller.set_alt_tab_enabled(True))
            z_windows = enumerate_windows(hidden_hwnds=controller.hidden_hwnds, preserve_z_order=True)
            self.assertTrue(any(w.hwnd == hwnd and w.is_hidden for w in z_windows))
            self.assertTrue(controller.activate_window_and_keep_hidden(hwnd))
            self.assertIn(hwnd, controller.hidden_hwnds)
            self.assertTrue(controller.set_alt_tab_enabled(False))

            self.assertEqual(controller.restore_all(), 1)
            self.assertEqual(len(controller.hidden_hwnds), 0)

            fg_hwnd, fg_pid = get_foreground_app_window()
            self.assertIsInstance(fg_hwnd, int)
            self.assertIsInstance(fg_pid, int)
        finally:
            controller.shutdown()
            root.destroy()


if __name__ == "__main__":
    unittest.main()
