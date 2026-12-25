"""The small desktop widget. Its program comes inside the Windows package; this module installs, starts and stops it."""
import filecmp
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import core

EXE = "agentvolley-widget.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "AgentVolley Widget"
WEBVIEW = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW_PAGE = "https://developer.microsoft.com/microsoft-edge/webview2/"
NO_WINDOW = 0x08000000


def packaged():
    """The program that came with this version, or None where there is no widget (macOS, Linux, a plain checkout)."""
    if sys.platform != "win32":
        return None
    here = Path(__file__).resolve()
    for path in (here.parent / "bin" / EXE, here.parents[2] / "widget" / "src-tauri" / "target" / "release" / EXE):
        if path.is_file():
            return path
    return None


def folder():
    return core.home() / "widget"


def wanted():
    """What the user chose: True, False, or None if they were never asked."""
    try:
        return json.loads((core.home() / "widget.json").read_text(encoding="utf-8"))["on"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _remember(on):
    core.home().mkdir(parents=True, exist_ok=True)
    (core.home() / "widget.json").write_text(json.dumps({"on": on}), encoding="utf-8")


def current():
    """Is the installed copy the one that came with this version?"""
    source, copy = packaged(), folder() / EXE
    return bool(source) and copy.is_file() and filecmp.cmp(source, copy, shallow=False)


def has_webview():
    """Windows 11 always has it, a few Windows 10 computers do not."""
    import winreg
    for root, prefix in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"),
                         (winreg.HKEY_CURRENT_USER, "Software\\")):
        try:
            with winreg.OpenKey(root, prefix + WEBVIEW) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def _start_with_windows(program):
    """program: the path to start when the user signs in, or None to stop that."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if program:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, '"%s"' % program)
            return
        try:
            winreg.DeleteValue(key, RUN_NAME)
        except FileNotFoundError:
            pass


def _stop():
    subprocess.run(["taskkill", "/F", "/IM", EXE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


def _launch(program):
    subprocess.Popen([str(program)], cwd=str(program.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, creationflags=NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)


def _insist(action):
    """Windows holds on to a program for a moment after it was stopped."""
    for left in range(20, -1, -1):
        try:
            return action()
        except FileNotFoundError:
            return None
        except PermissionError:
            if not left:
                raise core.VolleyError("The widget is still in use. Quit it from its icon next to the clock, then try again.")
            time.sleep(0.25)


def turn_on():
    """Runs from a copy, because Windows cannot replace a running program and `pip install --upgrade` would fail."""
    source, copy = packaged(), folder() / EXE
    if not source:
        raise core.VolleyError("The widget is only made for Windows so far." if sys.platform != "win32"
                               else "This copy of AgentVolley came without the widget.")
    if not has_webview():
        raise core.VolleyError("The widget needs Microsoft WebView2. Get it from %s, then run: volley widget" % WEBVIEW_PAGE)
    _stop()  # one that is open would not say hello again, and the person would see nothing happen
    if not current():
        folder().mkdir(parents=True, exist_ok=True)
        _insist(lambda: shutil.copyfile(source, copy))
    _start_with_windows(copy)
    _launch(copy)
    _remember(True)


def turn_off():
    if sys.platform == "win32":
        _start_with_windows(None)
        _stop()
        _insist(lambda: shutil.rmtree(folder()))
    _remember(False)


def forget():
    """For `volley setup --remove`: also as if they were never asked."""
    if wanted() is not None:
        turn_off()
        (core.home() / "widget.json").unlink(missing_ok=True)
