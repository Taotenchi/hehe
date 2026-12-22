"""Hotkey definitions, parsing, and formatting utilities for Windows RegisterHotKey."""

from __future__ import annotations

from dataclasses import dataclass

# Win32 Modifier flags
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# Supported virtual keys for user selection
KEY_OPTIONS: dict[str, int] = {
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): ord(str(d)) for d in range(0, 10)},
    **{f"F{i}": 0x70 + (i - 1) for i in range(1, 13)},
    "Space": 0x20,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "Home": 0x24,
    "End": 0x23,
    "PageUp": 0x21,
    "PageDown": 0x22,
}

VK_TO_NAME: dict[int, str] = {vk: name for name, vk in KEY_OPTIONS.items()}


@dataclass(frozen=True)
class HotkeySpec:
    """Represents a global Windows hotkey combination."""

    modifiers: int
    vk: int

    def format(self) -> str:
        """Return a human-readable hotkey label such as 'Ctrl + Alt + H'."""
        parts: list[str] = []
        if self.modifiers & MOD_CONTROL:
            parts.append("Ctrl")
        if self.modifiers & MOD_ALT:
            parts.append("Alt")
        if self.modifiers & MOD_SHIFT:
            parts.append("Shift")
        if self.modifiers & MOD_WIN:
            parts.append("Win")
        key_name = VK_TO_NAME.get(self.vk, f"0x{self.vk:02X}")
        parts.append(key_name)
        return " + ".join(parts)

    def to_dict(self) -> dict[str, int]:
        """Serialize hotkey to a JSON-friendly dictionary."""
        return {"modifiers": int(self.modifiers), "vk": int(self.vk)}

    @classmethod
    def from_dict(cls, data: dict[str, int], default: HotkeySpec) -> HotkeySpec:
        """Deserialize hotkey from a dictionary with fallback to default."""
        try:
            mods = int(data["modifiers"]) & (MOD_ALT | MOD_CONTROL | MOD_SHIFT | MOD_WIN)
            vk = int(data["vk"])
            if mods == 0 or vk not in VK_TO_NAME:
                return default
            return cls(modifiers=mods, vk=vk)
        except (KeyError, TypeError, ValueError):
            return default


DEFAULT_TARGET_HOTKEY = HotkeySpec(modifiers=MOD_CONTROL | MOD_ALT, vk=ord("H"))
DEFAULT_ACTIVE_HOTKEY = HotkeySpec(modifiers=MOD_CONTROL | MOD_ALT | MOD_SHIFT, vk=ord("H"))
DEFAULT_SWITCH_HOTKEY = HotkeySpec(modifiers=MOD_ALT, vk=ord("1"))
DEFAULT_SELF_HOTKEY = HotkeySpec(modifiers=MOD_CONTROL | MOD_ALT, vk=ord("M"))
