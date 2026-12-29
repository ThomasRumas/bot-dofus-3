"""Tests for feature 012: generic cross-platform focus service.

All focus IO is mocked — no real ``osascript``/``activate`` is ever run (which would
steal focus from the user's live session). The platform backend for macOS is exercised
by stubbing ``subprocess.run``; the factory's platform selection is exercised by
stubbing ``sys.platform``.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from bot_dofus_3.infrastructure import focus as focus_module
from bot_dofus_3.infrastructure.focus import (
    AppleScriptFocusService,
    FocusService,
    Win32FocusService,
    get_focus_service,
)


def test_focus_runs_osascript_with_dofus_script():
    # AC-1: default focus() runs osascript with the exact Dofus activate script.
    with patch.object(focus_module.subprocess, "run") as run:
        run.return_value = SimpleNamespace(returncode=0, stderr="")
        AppleScriptFocusService().focus()

    run.assert_called_once_with(
        ["osascript", "-e", 'tell application "Dofus" to activate'],
        capture_output=True,
        text=True,
        check=False,
    )


def test_focus_is_a_focus_service():
    # AC-3b (contract): AppleScriptFocusService implements the generic FocusService.
    assert isinstance(AppleScriptFocusService(), FocusService)


def test_focus_uses_custom_application_name():
    # EC-2: a custom application name is embedded in the AppleScript string.
    with patch.object(focus_module.subprocess, "run") as run:
        run.return_value = SimpleNamespace(returncode=0, stderr="")
        AppleScriptFocusService(application="MyGame").focus()

    (args, _kwargs) = run.call_args
    assert args[0] == ["osascript", "-e", 'tell application "MyGame" to activate']


def test_focus_raises_runtime_error_on_failure():
    # AC-3: a non-zero exit code surfaces as a RuntimeError carrying app name + stderr.
    with patch.object(focus_module.subprocess, "run") as run:
        run.return_value = SimpleNamespace(returncode=1, stderr="boom")
        with pytest.raises(RuntimeError, match="Dofus"):
            AppleScriptFocusService().focus()
        with pytest.raises(RuntimeError, match="boom"):
            AppleScriptFocusService().focus()


def test_get_focus_service_darwin_returns_apple_script():
    # AC-4: on this platform (darwin) the factory returns an AppleScriptFocusService.
    if sys.platform == "darwin":
        assert isinstance(get_focus_service(), AppleScriptFocusService)
    else:
        pytest.skip(f"not on darwin (sys.platform={sys.platform!r})")


def test_get_focus_service_win32_returns_win32_service(monkeypatch):
    # AC-5: win32 -> Win32FocusService (pygetwindow SetForegroundWindow backend).
    monkeypatch.setattr(sys, "platform", "win32")
    assert isinstance(get_focus_service(), Win32FocusService)


def test_get_focus_service_unsupported_raises_os_error(monkeypatch):
    # AC-5: an unknown platform -> OSError.
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(OSError):
        get_focus_service()
