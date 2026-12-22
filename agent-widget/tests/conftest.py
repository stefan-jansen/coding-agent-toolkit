"""Give every run its own X display, so a test window never opens on the desktop."""

import os
import shutil
import subprocess

_server = None


def pytest_configure(config):
    global _server
    os.environ.pop("DISPLAY", None)  # without Xvfb the UI tests skip
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ["GDK_BACKEND"] = "x11"
    if shutil.which("Xvfb") is None:
        return
    read, write = os.pipe()
    _server = subprocess.Popen(
        ["Xvfb", "-displayfd", str(write), "-screen", "0", "1280x1024x24", "-nolisten", "tcp"],
        pass_fds=[write],
        stderr=subprocess.DEVNULL,
    )
    os.close(write)
    with os.fdopen(read) as pipe:
        number = pipe.readline().strip()
    if number:
        os.environ["DISPLAY"] = f":{number}"


def pytest_unconfigure(config):
    if _server is not None:
        _server.terminate()
        _server.wait()
