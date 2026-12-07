"""Unit tests for MainWindow title and single-source package version."""

import re
import tomllib
from pathlib import Path

import customtkinter as ctk

import getdump
from getdump import format_version
from getdump.gui import main_window
from getdump.gui.main_window import MainWindow, format_window_title


def test_format_version():
    assert format_version("0.9.11b0") == "0.9.11beta"
    assert format_version("0.9.11b2") == "0.9.11beta2"
    assert format_version("1.0.1") == "1.0.1"
    assert format_version("0.1.1rc3") == "0.1.1rc3"


def test_format_window_title_uses_package_version(monkeypatch):
    assert format_window_title() == "GetDump v0.9.11beta"
    assert format_window_title() == f"GetDump v{format_version(getdump.__version__)}"

    monkeypatch.setattr(getdump, "__version__", "9.9.9b2")
    assert format_window_title() == "GetDump v9.9.9beta2"

    monkeypatch.setattr(getdump, "__version__", "9.9.9rc1")
    assert format_window_title() == "GetDump v9.9.9rc1"


def test_main_window_init_sets_title_from_package_version(monkeypatch):
    recorded_titles: list[str] = []

    monkeypatch.setattr(ctk.CTk, "__init__", lambda self: None)
    monkeypatch.setattr(MainWindow, "title", lambda self, value: recorded_titles.append(value))
    monkeypatch.setattr(MainWindow, "geometry", lambda self, value: None)
    monkeypatch.setattr(MainWindow, "minsize", lambda self, w, h: None)
    monkeypatch.setattr(MainWindow, "grid_columnconfigure", lambda self, *a, **kw: None)
    monkeypatch.setattr(MainWindow, "grid_rowconfigure", lambda self, *a, **kw: None)
    monkeypatch.setattr(MainWindow, "_init_header_inputs", lambda self: None)
    monkeypatch.setattr(MainWindow, "_init_step_controls", lambda self: None)
    monkeypatch.setattr(MainWindow, "_init_course_tree", lambda self: None)
    monkeypatch.setattr(MainWindow, "_init_download_controls", lambda self: None)
    monkeypatch.setattr(MainWindow, "_init_log_panel", lambda self: None)
    monkeypatch.setattr(main_window, "install_editing_shortcuts", lambda win: None)

    MainWindow()
    monkeypatch.setattr(getdump, "__version__", "0.9.12b3")
    MainWindow()
    assert recorded_titles == ["GetDump v0.9.11beta", "GetDump v0.9.12beta3"]


def test_package_version_matches_pyproject_and_no_hardcoded_gui_version():
    from packaging.version import Version

    repo_root = Path(__file__).resolve().parent.parent
    pyproject_data = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    assert getdump.__version__ == pyproject_data["project"]["version"]
    assert getdump.__version__ == "0.9.11b0"
    assert Version(getdump.__version__) > Version("0.1.1rc3")

    main_window_src = (repo_root / "getdump" / "gui" / "main_window.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"GetDump\s+v\d+\.\d+", main_window_src)
