"""Start the tray with no console window at all.

Windows Terminal is the default console host on Windows 11, and it ignores
`-WindowStyle Hidden`: a scheduled powershell task therefore leaves an empty terminal
sitting in the taskbar for as long as the tray runs. wscript has the same problem because
the child is still a console application.

pythonw.exe has no console of its own, and DETACHED_PROCESS tells Windows not to give the
child one either, so the tray gets a process with no window and nothing appears anywhere.

    pythonw.exe scripts\\tray_host.py
"""
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.dirname(HERE)                     # <install>\\bin
ROOT = os.path.dirname(BIN) if os.path.basename(BIN).lower() == "bin" else BIN
TRAY = os.path.join(BIN, "tools", "tray.ps1")

CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000


def main():
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", TRAY],
        cwd=ROOT,
        # CREATE_NO_WINDOW alone: the child gets a console with no window, so Windows
        # Terminal is never asked to host it. DETACHED_PROCESS gives no console at all, and
        # powershell stalls before it runs a line of the script.
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
