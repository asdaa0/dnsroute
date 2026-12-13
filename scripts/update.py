"""update - is there a newer release, and install it when somebody asks.

    python scripts/update.py --check    one request, writes state/update.json, prints one line
    python scripts/update.py --json     the state file, for the tray
    python scripts/update.py            check, download, verify, then run setup.cmd

The check is one GET of the newest release from the GitHub API and nothing else: no
identifier, no query string, no telemetry, and `update.check = false` in dnsroute.toml stops
it entirely. The check runs once a day from the keep-alive task (ensure.py), which is already
there, so this adds no task, no service and no process.

Nothing is ever installed on its own. A tool that rewrites DNS rules must not replace itself
while nobody is looking: the check only writes a state file, and an install happens when a
person runs `dnsroute.bat update` or clicks the tray item. That path is the same setup.cmd an
install uses, so settings, the list and the tunnels are kept.

Prereleases count as releases here (a 0.x build is published as a prerelease, and it has to
be installable and updatable for the first release to be tested at all).
"""
import hashlib
import json
import os
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import dnsroute_lib as L

REPO = "asdaa0/dnsroute"
# per_page=1 and no /latest: /releases/latest hides prereleases, and the whole point of a 0.x
# tag is that it is the newest thing to install. Drafts are never in this list.
RELEASES = "https://api.github.com/repos/%s/releases?per_page=1" % REPO
UA = "dnsroute-update"
STATE_FILE = os.path.join(L.STATE, "update.json")
DAY = 24 * 3600
TIMEOUT = 8


def _version_file():
    """Where VERSION lives: beside the program (bin\\VERSION) in an install, at the root in a
    checkout. tools\\setup.ps1 makes the same test when it reports the previous version."""
    for path in (os.path.join(C.BIN, "VERSION"), os.path.join(C.ROOT, "VERSION")):
        if os.path.exists(path):
            return path
    return os.path.join(C.ROOT, "VERSION")


def current():
    """The version this install is running."""
    try:
        with open(_version_file(), encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return "0.0.0"


def parts(version):
    """1.2.3 -> (1, 2, 3). A prerelease suffix compares as its release (1.0.0-rc1 -> 1.0.0),
    which is enough here: the only ordering that matters is 0.9.0 < 0.9.1 < 1.0.0."""
    core = version.strip().lstrip("vV").split("-")[0]
    out = []
    for bit in core.split("."):
        try:
            out.append(int(bit))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def newer(candidate, than):
    return parts(candidate) > parts(than)


def get(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout,
                                context=ssl.create_default_context()) as r:
        return r.read()


def draw(done, total):
    """One line, redrawn: a bar and the numbers, because a 17 MB download with no output looks
    like a hang."""
    width = 28
    pct = int(100 * done / total)
    filled = int(width * pct / 100)
    sys.stdout.write("\r  [%s%s] %3d%%  %.1f / %.1f MB" %
                     ("#" * filled, "-" * (width - filled), pct, done / 1e6, total / 1e6))
    sys.stdout.flush()


def fetch(url, path):
    """Download to a file, with the bar when somebody is watching (a console, not a task)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180,
                                context=ssl.create_default_context()) as r:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        live = sys.stdout.isatty() and total > 0
        with open(path, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if live:
                    draw(done, total)
        if live:
            sys.stdout.write("\n")
            sys.stdout.flush()
    return done


def release():
    """The newest published release: (version, {asset name: download url})."""
    data = json.loads(get(RELEASES).decode("utf-8"))
    if not data:
        raise RuntimeError("no releases yet")
    assets = {a["name"]: a["browser_download_url"] for a in data[0].get("assets", [])}
    if "VERSION" not in assets:
        raise RuntimeError("the newest release has no VERSION asset")
    return get(assets["VERSION"]).decode("utf-8").strip(), assets


def _claim(name):
    """Take a lock without waiting. Returns its path, or None when somebody else has it.

    The tray click, the keep-alive task and a second click can all ask at once; two checks
    writing the same state file is the one thing that must not happen.
    """
    os.makedirs(L.STATE, exist_ok=True)
    path = os.path.join(L.STATE, name)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return path
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) > 60:
                    os.remove(path)          # a killed process left it behind
                    continue
            except OSError:
                pass
            return None
    return None


def check(quiet=False):
    """Ask once, record the answer, never raise: this runs from a keep-alive task.

    A failed check keeps the previous answer. GitHub being unreachable for a day does not
    make an available update disappear, and it must not put an error in front of anyone.
    """
    lock = _claim("update.lock")
    if not lock:
        # a check is already running; it writes the same file, so there is nothing to add
        return L.load_json(STATE_FILE, {"current": current()})
    try:
        previous = L.load_json(STATE_FILE, {})
        ver = current()
        state = {"checked": time.strftime("%Y-%m-%dT%H:%M:%S"), "current": ver,
                 "latest": previous.get("latest", ""), "newer": previous.get("newer", False)}
        try:
            latest, _ = release()
            state.update(latest=latest, newer=newer(latest, ver))
            state.pop("error", None)
        except Exception as e:
            state["error"] = str(e)[:200]
        L.save_json(STATE_FILE, state)
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass

    if not quiet:
        if state["newer"]:
            print("update: %s available (this install is %s)" % (state["latest"], ver))
        elif state.get("error"):
            print("update: could not check (%s)" % state["error"])
        else:
            print("update: %s is the newest release" % ver)
    return state


def install():
    """Ask again, then download the newest release, prove the hash, and run its setup.cmd.

    The answer the menu showed can be old: it may be the daily check from this morning, or a
    release may have been published while the menu sat open. So the newest release is asked for
    again here, in one call, and what that call returns is what installs - never the version the
    line happened to say. setup.cmd is what asks for admin (it starts itself elevated), so this
    part needs no privilege at all, and the install is the same path an upgrade has always taken.
    """
    ver = current()
    shown = L.load_json(STATE_FILE, {}).get("latest", "")
    try:
        latest, assets = release()
    except Exception as e:
        print("could not reach GitHub: %s" % e)
        print("  nothing was installed. Try again, or take the zip from the releases page.")
        return 1

    if not newer(latest, ver):
        print("dnsroute %s is the newest release - nothing to install" % ver)
        return 0
    if shown and shown != latest:
        print("  %s was published after the line last asked (it showed %s)" % (latest, shown))
    print("  installing %s (this install is %s)" % (latest, ver))

    zip_name = "dnsroute-%s.zip" % latest
    missing = [n for n in (zip_name, zip_name + ".sha256") if n not in assets]
    if missing:
        print("release %s is missing %s - not installing" % (latest, ", ".join(missing)))
        return 1

    tmp = tempfile.mkdtemp(prefix="dnsroute-update-")
    zpath = os.path.join(tmp, zip_name)
    print("  downloading %s" % zip_name)
    try:
        fetch(assets[zip_name], zpath)
        want = get(assets[zip_name + ".sha256"]).decode("ascii").split()[0].lower()
    except Exception as e:
        print("could not download it: %s" % e)
        print("  nothing was installed.")
        return 1

    with open(zpath, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != want:
        print("the download does not match its sha256 - not installing")
        print("  expected %s" % want)
        print("  got      %s" % got)
        return 1

    with zipfile.ZipFile(zpath) as z:
        z.extractall(tmp)
    setup = os.path.join(tmp, "dnsroute-%s" % latest, "setup.cmd")
    if not os.path.exists(setup):
        print("the release has no setup.cmd - not installing")
        return 1

    # the installer raises its own UAC prompt and shows its own result; this process is done
    subprocess.Popen(["cmd.exe", "/c", setup], cwd=os.path.dirname(setup),
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    # the state file is about to be wrong: it says "0.9.13 available" while 0.9.13 installs, and
    # nothing would rewrite it until tomorrow's check. The tray compares against VERSION as
    # well, but the file should not lie either.
    L.save_json(STATE_FILE, {"checked": time.strftime("%Y-%m-%dT%H:%M:%S"), "current": latest,
                             "latest": latest, "newer": False})
    print("dnsroute %s downloaded and verified - the installer window shows the result" % latest)
    return 0


def main(argv):
    if "--json" in argv:
        print(json.dumps(L.load_json(STATE_FILE, {"current": current()}), indent=2))
        return 0
    if "--check" in argv:
        check()
        return 0
    return install()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
