"""Unit tests for layout-independent editing shortcuts."""

import tkinter as tk
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from getdump.gui.shortcuts import (
    CONTROL_MASK,
    SHIFT_MASK,
    WIN32_ALT_MASK,
    X11_ALT_MASK,
    _on_control_keypress,
    install_editing_shortcuts,
    resolve_editing_virtual_event,
)


@pytest.mark.parametrize(
    ("keycode", "keysym", "expected"),
    [
        (86, "Cyrillic_em", "<<Paste>>"),
        (86, "??", "<<Paste>>"),
        (67, "Cyrillic_es", "<<Copy>>"),
        (88, "Cyrillic_che", "<<Cut>>"),
        (65, "Cyrillic_ef", "<<SelectAll>>"),
        (90, "Cyrillic_ya", "<<Undo>>"),
        (89, "Cyrillic_en", "<<Redo>>"),
    ],
)
def test_win32_non_latin_shortcuts(keycode: int, keysym: str, expected: str):
    assert (
        resolve_editing_virtual_event(
            keysym=keysym,
            keycode=keycode,
            state=CONTROL_MASK,
            windowingsystem="win32",
        )
        == expected
    )


def test_win32_allows_capslock_and_numlock():
    # CapsLock (0x2) + NumLock (0x8 on Windows Tk) + Control (0x4)
    state = CONTROL_MASK | 0x0002 | 0x0008
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_EM",
            keycode=86,
            state=state,
            windowingsystem="win32",
        )
        == "<<Paste>>"
    )


@pytest.mark.parametrize("keysym", ["a", "c", "v", "x", "y", "z", "A", "V"])
def test_latin_keysyms_pass_through_to_native_tk(keysym: str):
    assert (
        resolve_editing_virtual_event(
            keysym=keysym,
            keycode=86,
            state=CONTROL_MASK,
            windowingsystem="win32",
        )
        is None
    )


def test_ignores_altgr_shift_and_missing_control():
    # AltGr on Windows sets Control + WIN32_ALT_MASK
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_em",
            keycode=86,
            state=CONTROL_MASK | WIN32_ALT_MASK,
            windowingsystem="win32",
        )
        is None
    )
    # Ctrl+Shift
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_em",
            keycode=86,
            state=CONTROL_MASK | SHIFT_MASK,
            windowingsystem="win32",
        )
        is None
    )
    # Without Control
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_em",
            keycode=86,
            state=0,
            windowingsystem="win32",
        )
        is None
    )


def test_x11_cyrillic_and_modifiers():
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_em",
            keycode=55,
            state=CONTROL_MASK | 0x0010,  # NumLock on X11
            windowingsystem="x11",
        )
        == "<<Paste>>"
    )
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_em",
            keycode=55,
            state=CONTROL_MASK | X11_ALT_MASK,
            windowingsystem="x11",
        )
        is None
    )


def test_aqua_is_not_intercepted():
    assert (
        resolve_editing_virtual_event(
            keysym="Cyrillic_em",
            keycode=86,
            state=CONTROL_MASK,
            windowingsystem="aqua",
        )
        is None
    )


def _make_mock_widget(widget_cls: type, windowingsystem: str = "win32") -> MagicMock:
    widget = MagicMock(spec=widget_cls)
    widget.tk = MagicMock()
    widget.tk.call.return_value = windowingsystem
    return widget


def test_on_control_keypress_dispatches_for_entry_and_text():
    entry = _make_mock_widget(tk.Entry)

    result = _on_control_keypress(
        SimpleNamespace(widget=entry, keysym="Cyrillic_em", keycode=86, state=CONTROL_MASK)
    )
    assert result == "break"
    entry.event_generate.assert_called_once_with("<<Paste>>")

    text = _make_mock_widget(tk.Text)

    result_text = _on_control_keypress(
        SimpleNamespace(widget=text, keysym="Cyrillic_es", keycode=67, state=CONTROL_MASK)
    )
    assert result_text == "break"
    text.event_generate.assert_called_once_with("<<Copy>>")


def test_on_control_keypress_ignores_latin_and_non_text_widgets():
    entry = _make_mock_widget(tk.Entry)
    assert (
        _on_control_keypress(
            SimpleNamespace(widget=entry, keysym="v", keycode=86, state=CONTROL_MASK)
        )
        is None
    )
    entry.event_generate.assert_not_called()

    button = _make_mock_widget(tk.Button)
    assert (
        _on_control_keypress(
            SimpleNamespace(widget=button, keysym="Cyrillic_em", keycode=86, state=CONTROL_MASK)
        )
        is None
    )
    button.event_generate.assert_not_called()


def test_install_editing_shortcuts_binds_control_keypress():
    window = MagicMock(spec=tk.Misc)
    install_editing_shortcuts(window)
    window.bind.assert_called_once_with("<Control-KeyPress>", _on_control_keypress, add="+")
