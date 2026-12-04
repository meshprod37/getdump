"""Layout-independent editing shortcuts for Tkinter Entry and Text widgets."""

import tkinter as tk
from typing import Any

CONTROL_MASK = 0x0004
SHIFT_MASK = 0x0001
WIN32_ALT_MASK = 0x20000
X11_ALT_MASK = 0x0008

LATIN_EDITING_KEYSYMS = frozenset({"a", "c", "v", "x", "y", "z"})

# Windows virtual-key codes for layout-independent Ctrl+<key> editing shortcuts
WIN32_KEYCODE_TO_VIRTUAL_EVENT: dict[int, str] = {
    65: "<<SelectAll>>",  # VK_A
    67: "<<Copy>>",       # VK_C
    86: "<<Paste>>",      # VK_V
    88: "<<Cut>>",        # VK_X
    89: "<<Redo>>",       # VK_Y
    90: "<<Undo>>",       # VK_Z
}

# Fallback mapping by Cyrillic keysym for X11/non-win32 environments
CYRILLIC_KEYSYM_TO_VIRTUAL_EVENT: dict[str, str] = {
    "cyrillic_ef": "<<SelectAll>>",  # ф (A)
    "cyrillic_es": "<<Copy>>",       # с (C)
    "cyrillic_em": "<<Paste>>",      # м (V)
    "cyrillic_che": "<<Cut>>",       # ч (X)
    "cyrillic_en": "<<Redo>>",       # н (Y)
    "cyrillic_ya": "<<Undo>>",       # я (Z)
}


def resolve_editing_virtual_event(
    *,
    keysym: str,
    keycode: int,
    state: int,
    windowingsystem: str,
) -> str | None:
    """Resolve a Tk virtual editing event for non-Latin Ctrl+<key> combinations.

    Returns ``None`` when native Tk handling should proceed (e.g. macOS, Latin
    keysyms, missing Control modifier, or Shift/Alt modifiers held).
    """
    if windowingsystem not in {"win32", "x11"}:
        return None
    if not (state & CONTROL_MASK) or (state & SHIFT_MASK):
        return None

    alt_mask = WIN32_ALT_MASK if windowingsystem == "win32" else X11_ALT_MASK
    if state & alt_mask:
        return None

    keysym_lower = (keysym or "").lower()
    if keysym_lower in LATIN_EDITING_KEYSYMS:
        return None

    if windowingsystem == "win32":
        return WIN32_KEYCODE_TO_VIRTUAL_EVENT.get(keycode)
    return CYRILLIC_KEYSYM_TO_VIRTUAL_EVENT.get(keysym_lower)


def _on_control_keypress(event: Any) -> str | None:
    """Dispatch virtual editing events for Entry and Text widgets on non-Latin layouts."""
    widget = getattr(event, "widget", None)
    if not isinstance(widget, (tk.Entry, tk.Text)):
        return None

    windowingsystem = str(widget.tk.call("tk", "windowingsystem"))
    virtual_event = resolve_editing_virtual_event(
        keysym=getattr(event, "keysym", ""),
        keycode=getattr(event, "keycode", 0),
        state=getattr(event, "state", 0),
        windowingsystem=windowingsystem,
    )
    if virtual_event is None:
        return None

    widget.event_generate(virtual_event)
    return "break"


def install_editing_shortcuts(window: tk.Misc) -> None:
    """Bind layout-independent Ctrl+A/C/V/X/Y/Z shortcuts on a root/toplevel window."""
    window.bind("<Control-KeyPress>", _on_control_keypress, add="+")
