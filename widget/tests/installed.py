"""Uses the installed Windows package the way a person does. Run by the widget workflow, not by the normal tests."""
import subprocess
import sys
import time
import winreg

from agentvolley import widget

sys.stdout.reconfigure(encoding="utf-8")

def volley(*args):
    done = subprocess.run([sys.executable, "-m", "agentvolley", *args], capture_output=True, encoding="utf-8", errors="replace")
    print("volley", *args, "->", done.returncode, done.stdout, done.stderr)
    assert done.returncode == 0


def running():
    listed = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + widget.EXE], capture_output=True, text=True).stdout
    return listed.count(widget.EXE)


def starts_with_windows():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, widget.RUN_KEY) as key:
            return winreg.QueryValueEx(key, widget.RUN_NAME)[0]
    except FileNotFoundError:
        return None


copy = widget.folder() / widget.EXE
assert widget.packaged().parent.name == "bin", "this is not the installed package"
volley("widget")
time.sleep(8)
assert running() == 1, "it did not stay open"
assert starts_with_windows() == '"%s"' % copy
volley("widget")
time.sleep(4)
assert running() == 1, "a second one was started"
with open(copy, "rb") as program:
    original = program.read()
subprocess.run(["taskkill", "/F", "/IM", widget.EXE], check=True)
time.sleep(1)
copy.write_bytes(original + b"older")  # as if it came from another version
subprocess.Popen([str(copy)])
time.sleep(4)
volley("widget")  # has to stop the running one first
time.sleep(4)
assert widget.current() and running() == 1
subprocess.run([sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", sys.argv[1]], check=True)  # while it runs
volley("widget", "--off")
assert running() == 0 and starts_with_windows() is None and not copy.exists()
print("All good.")
