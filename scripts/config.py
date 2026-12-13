"""One settings file, read the same way by every part of dnsroute.

Before this, each setting was a file that existed or did not: state/bypass.off meant paused,
state/listed-only.on meant "listed only", state/vpn-force.on meant "show the vpn menu". Nine
settings, nine files, and nothing in one place to look at. Now there is one dnsroute.toml,
read with tomllib from the standard library, and every script asks this module.

Order of precedence, lowest first:

    the defaults in this file
    dnsroute.toml
    the environment (DNSROUTE_ROUTE_SCOPE=listed)
    the command line (--scope=listed)

so a one-off run can override the file without editing it, and the file stays the thing a
person reads to find out how the program is set up.
"""
import json
import os
import shutil
import sys
import time

try:
    import tomllib
except ImportError:                                    # pragma: no cover - 3.11 is the floor
    tomllib = None


def _install_root():
    """The folder holding dnsroute.toml, whether this is an install or the source tree.

    Installed layout is <install>\\bin\\scripts\\config.py; the source tree is
    <repo>\\scripts\\config.py. The name of the parent tells them apart, so the same code
    runs both ways without an environment variable to set.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    parent = os.path.dirname(here)
    if os.path.basename(parent).lower() == "bin":
        return os.path.dirname(parent)
    return parent


ROOT = _install_root()
BIN = os.path.join(ROOT, "bin") if os.path.basename(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))).lower() == "bin" else os.path.dirname(os.path.abspath(__file__))

# Two folders, and the split is what an uninstall has to respect:
#
#   <install>            the program. Uninstall removes it.
#   %APPDATA%\dnsroute   everything that is yours: dnsroute.toml, blocked-domains.txt, vpn\,
#                        and the logs\ and state\ the program keeps about itself. Uninstall
#                        removes logs and state and leaves the rest, so a reinstall keeps the
#                        settings, the list and the tunnels.
#
# A checkout keeps the same folder beside the code, so developing never writes into the user
# profile.
_SOURCE = not os.path.basename(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))).lower() == "bin"


def _user_dir():
    if _SOURCE:
        return os.path.join(ROOT, "data")
    appdata = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(appdata, "dnsroute")


DATA = _user_dir()
LOGS = os.path.join(DATA, "logs")
STATE = os.path.join(DATA, "state")
TOML = os.path.join(DATA, "dnsroute.toml")
LEGACY_INI = os.path.join(ROOT, "dnsroute.ini")
# the layout before bin\: a 1.3 install kept the ini beside the program, not inside it
LEGACY_INI_OLD = os.path.join(os.path.dirname(ROOT), "dnsroute.ini")
BLOCKED_FILE = os.path.join(DATA, "blocked-domains.txt")

# section, key, default, comment. This order is the order in the file.
DEFAULTS = [
    ("route", "scope", "all",
     "all | listed  -  every name, or only the names in blocked-domains.txt"),
    ("route", "dns", "dnsroute",
     "dnsroute | cloudflare  -  cloudflare pauses everything and the block page comes back"),
    ("background", "watcher", True,
     "put the routing rules back when Windows or a VPN wipes them"),
    ("background", "keepalive", True,
     "restart the resolver if it stops answering"),
    ("background", "record", True,
     "add newly blocked names to blocked-domains.txt as you browse"),
    ("background", "learn", False,
     "off by default: reads your browser history; run one pass with dnsroute.bat learn"),
    ("vpn", "show", "auto",
     "auto | always | never  -  auto shows the vpn lines only when vpn\\ has a .conf"),
    ("vpn", "dir", "vpn",
     "folder with the WireGuard .conf files, relative to this one"),
    ("vpn", "config", "",
     "the config in use, empty for none"),
    ("update", "check", True,
     "ask GitHub once a day whether a newer release exists; false never contacts it"),
    ("tray", "icon", "bird",
     "bird | badge  -  the dove in the status colour, or a white dove with a dot in the corner"),
]

# old flag files, for an install that predates the settings file
LEGACY_FLAGS = [
    ("state/bypass.off", "route.dns", "cloudflare"),
    ("state/listed-only.on", "route.scope", "listed"),
    ("state/record.off", "background.record", False),
    ("state/vpn-force.on", "vpn.show", "always"),
]

# A setting that was renamed keeps its value when the file is brought forward. Without this,
# an upgrade would silently drop whatever the person had chosen under the old name and hand
# them the default - the one outcome a settings file must never produce.
RENAMES = [
    ("background.preflight", "background.learn"),
    ("background.precheck", "background.learn"),
]

_TRUE = ("on", "yes", "true", "1")
_FALSE = ("off", "no", "false", "0")


def _log(msg):
    try:
        logs = os.path.join(DATA, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(LOGS, "config.log"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def _toml_value(value):
    """How a value is written: true/false bare, everything else as a quoted string."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return '"%s"' % str(value).replace('"', '\\"')


def _template():
    lines = [
        "# dnsroute.toml - every setting in one place.",
        "#",
        "# Edit and save: the tray applies it within a second, no button to press.",
        "# Nothing here is lost on an upgrade: a setting this version drops is removed, one it",
        "# renames keeps its value, and the file before the change is kept beside it as",
        "# dnsroute.toml.previous.",
        "# A command line flag wins over this file for that run: --scope=listed",
        "",
    ]
    section = None
    for sec, key, value, comment in DEFAULTS:
        if sec != section:
            if section is not None:
                lines.append("")
            lines.append("[%s]" % sec)
            section = sec
        lines.append("# %s" % comment)
        lines.append("%s = %s" % (key, _toml_value(value)))
    lines.append("")
    return "\n".join(lines)


def _write_atomic(text):
    """Replace the file in one step, so no reader ever sees half of it.

    The tray, the watcher and a task all read dnsroute.toml, sometimes while it is being
    written. open(..., "w") truncates first, and in that window the file does not parse, so
    every reader falls back to the defaults - a pause nobody asked for. Writing beside the
    file and renaming it over the top closes the window. Windows can refuse the rename while
    another process has the file open, so it is retried rather than lost.
    """
    tmp = TOML + ".tmp-%d" % os.getpid()
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError:
        return False
    for _ in range(10):
        try:
            os.replace(tmp, TOML)
            return True
        except OSError:
            time.sleep(0.05)
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


def ensure_file():
    """Write the file with its comments the first time, so there is something to read."""
    if os.path.exists(TOML):
        return False
    try:
        os.makedirs(DATA, exist_ok=True)
    except OSError:
        return False
    return _write_atomic(_template())


def _read_text():
    try:
        with open(TOML, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _parse_text(text):
    """section.key -> value, or None when the text does not parse at all."""
    if tomllib is None:
        return {}
    try:
        data = tomllib.loads(text)
    except Exception:
        return None
    out = {}
    for sec, pairs in data.items():
        if isinstance(pairs, dict):
            for key, value in pairs.items():
                out["%s.%s" % (sec, key)] = value
        else:
            out[sec] = pairs
    return out


# --- the file as lines, so a change can be made without touching anything else -----------
#
# Every helper below works on the list of lines and re-scans it. The file is a few dozen
# lines, so the cost is nothing, and it keeps a person's own comments, ordering and spacing
# exactly as they left them.

def _default_for(name):
    for sec, key, value, comment in DEFAULTS:
        if "%s.%s" % (sec, key) == name:
            return value, comment
    return None, None


def _default_sections():
    out = []
    for sec, _, _, _ in DEFAULTS:
        if sec not in out:
            out.append(sec)
    return out


def _header(lines, sec):
    for i, raw in enumerate(lines):
        text = raw.strip()
        if text.startswith("[") and text.endswith("]") and text[1:-1].strip().lower() == sec:
            return i
    return None


def _section_end(lines, start):
    for i in range(start + 1, len(lines)):
        text = lines[i].strip()
        if text.startswith("[") and text.endswith("]"):
            return i
    return len(lines)


def _key_index(lines, sec, key):
    start = _header(lines, sec)
    if start is None:
        return None
    for i in range(start + 1, _section_end(lines, start)):
        text = lines[i].strip()
        if not text or text.startswith(("#", ";")):
            continue
        if "=" in text and text.split("=", 1)[0].strip().lower() == key:
            return i
    return None


def _present_keys(lines):
    out, sec = [], None
    for raw in lines:
        text = raw.strip()
        if text.startswith("[") and text.endswith("]"):
            sec = text[1:-1].strip().lower()
            continue
        if not sec or not text or text.startswith(("#", ";")):
            continue
        if "=" in text:
            out.append("%s.%s" % (sec, text.split("=", 1)[0].strip().lower()))
    return out


def _present_sections(lines):
    out = []
    for raw in lines:
        text = raw.strip()
        if text.startswith("[") and text.endswith("]"):
            name = text[1:-1].strip().lower()
            if name not in out:
                out.append(name)
    return out


def _insert_key(lines, sec, key, value, comment):
    """Add one setting at the end of its section, comment above it, in the template's shape."""
    entry = []
    if comment:
        entry.append("# %s" % comment)
    entry.append("%s = %s" % (key, _toml_value(value)))
    start = _header(lines, sec)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            lines.append("")
        lines.append("[%s]" % sec)
        lines.extend(entry)
        return
    last = _section_end(lines, start) - 1
    while last > start and not lines[last].strip():
        last -= 1
    lines[last + 1:last + 1] = entry


def _drop_key(lines, sec, key):
    """Remove a setting and the comment block directly above it, and nothing else."""
    i = _key_index(lines, sec, key)
    if i is None:
        return False
    start = i
    j = i - 1
    while j >= 0 and lines[j].strip().startswith("#"):
        start = j
        j -= 1
    del lines[start:i + 1]
    return True


def _drop_section(lines, sec):
    start = _header(lines, sec)
    if start is None:
        return False
    end = _section_end(lines, start)
    del lines[start:end]
    # the blank line that separated it would otherwise double up with the one before it
    if 0 < start < len(lines) and not lines[start - 1].strip() and not lines[start].strip():
        del lines[start]
    return True


def reconcile(verbose=False):
    """Bring dnsroute.toml up to the settings this version knows, in place.

    Three things can happen to a setting between two versions, and each is handled without
    touching anything else in the file:

    * added    - the line and its comment are written into its section
    * renamed  - the value moves to the new name, the old line goes (RENAMES)
    * removed  - the line and its comment go, and the key is named in logs\\config.log

    A value the person set is never rewritten, and their own comments, order and spacing
    survive: the edits are insertions and deletions of single settings. The file is copied to
    dnsroute.toml.previous before it is changed, and the result is parsed again before it
    replaces the old one - a rewrite that would not read is discarded, not saved.

    Returns the list of changes, empty when the file was already right.
    """
    ensure_file()
    text = _read_text()
    if not text.strip():
        return []
    if _parse_text(text) is None:
        _log("could not read %s: left alone, the defaults are in use" % TOML)
        return []

    lines = text.splitlines()
    changes = []

    # renamed first, so the new name is not added as a fresh default and the old value lost
    for old, new in RENAMES:
        osec, okey = old.split(".", 1)
        nsec, nkey = new.split(".", 1)
        if _key_index(lines, osec, okey) is None:
            continue
        old_value = (_parse_text("\n".join(lines)) or {}).get(old)
        if _key_index(lines, nsec, nkey) is None and old_value is not None:
            default, comment = _default_for(new)
            _insert_key(lines, nsec, nkey, _coerce(new, old_value, default), comment)
            changes.append("%s -> %s (renamed, value kept)" % (old, new))
        if _drop_key(lines, osec, okey):
            changes.append("dropped %s (renamed to %s)" % (old, new))

    # a setting this version no longer has
    known = set("%s.%s" % (sec, key) for sec, key, _, _ in DEFAULTS)
    known |= set(new for _, new in RENAMES)
    for name in _present_keys(lines):
        if name in known:
            continue
        sec, key = name.split(".", 1)
        if _drop_key(lines, sec, key):
            changes.append("dropped %s (no longer a setting)" % name)

    # a whole section this version no longer has
    for sec in _present_sections(lines):
        if sec in _default_sections():
            continue
        if _drop_section(lines, sec):
            changes.append("dropped [%s] (no longer a section)" % sec)

    # a setting this version has and the file does not
    for sec, key, value, comment in DEFAULTS:
        name = "%s.%s" % (sec, key)
        if name in _present_keys(lines):
            continue
        _insert_key(lines, sec, key, value, comment)
        changes.append("added %s = %s" % (name, _toml_value(value)))

    if not changes:
        return []
    new_text = "\n".join(lines).rstrip("\n") + "\n"
    if new_text == text:
        return []
    if _parse_text(new_text) is None:
        _log("reconcile produced a file that would not read; the old one was kept")
        return []
    try:
        shutil.copyfile(TOML, TOML + ".previous")
    except OSError:
        pass
    if not _write_atomic(new_text):
        _log("could not write %s; the old one was kept" % TOML)
        return []
    for change in changes:
        _log("settings: " + change)
    if verbose:
        print("\n".join(changes))
    return changes


def _read_file():
    """section.key -> value, or {} when the file is missing or unreadable."""
    if tomllib is None or not os.path.exists(TOML):
        return {}
    try:
        with open(TOML, "rb") as f:
            data = tomllib.load(f)
    except Exception as e:                       # a typo must not take the program down
        _log("could not read %s: %s - using the defaults" % (TOML, e))
        return {}
    out = {}
    for sec, pairs in data.items():
        if isinstance(pairs, dict):
            for key, value in pairs.items():
                out["%s.%s" % (sec, key)] = value
        else:
            out[sec] = pairs
    return out


def _coerce(name, value, default):
    """Keep the type the default has, so on/off and true/false both work by hand."""
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        return default
    return str(value)


def load():
    """Everything the program needs to know, with the overrides applied."""
    ensure_file()
    values = {"%s.%s" % (sec, key): value for sec, key, value, _ in DEFAULTS}
    for name, value in _read_file().items():
        if name in values:
            values[name] = _coerce(name, value, values[name])

    for name in list(values):
        env = "DNSROUTE_" + name.replace(".", "_").upper()
        if os.environ.get(env):
            values[name] = _coerce(name, os.environ[env].strip(), values[name])

    # --scope=listed, --vpn-show=always; anything without an '=' is a script's own argument
    for arg in sys.argv[1:]:
        if not arg.startswith("--") or "=" not in arg:
            continue
        key, value = arg[2:].split("=", 1)
        name = key.strip().lower().replace("-", ".")
        if "." not in name:
            name = "route." + name
        if name in values:
            values[name] = _coerce(name, value.strip(), values[name])
    return values


def get(name, values=None):
    values = values if values is not None else load()
    return values.get(name, "")


def on(name, values=None):
    value = get(name, values)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE


def set_value(name, value):
    """Change one setting in place, leaving every other line and comment alone."""
    ensure_file()
    sec, key = name.split(".", 1)
    default = next((d for s, k, d, _ in DEFAULTS if s == sec and k == key), "")
    rendered = _toml_value(_coerce(name, value, default))

    try:
        with open(TOML, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return False

    inside, done = False, False
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            inside = stripped[1:-1].strip().lower() == sec
            continue
        if inside and "=" in stripped and not stripped.startswith(("#", ";")):
            if stripped.split("=", 1)[0].strip().lower() == key:
                lines[i] = "%s = %s" % (key, rendered)
                done = True
                break
    if not done:
        # the key is not in the file: put it where the template would have it, comment and
        # all, so a setting the tray writes reads like one written at install time
        default, comment = _default_for(name)
        _insert_key(lines, sec, key, _coerce(name, value, default), comment)

    # the backup is taken on every write, not only by reconcile(): the tray changes settings
    # too, and a "previous" that is a week older than the last good file is not a backup
    try:
        shutil.copy2(TOML, TOML + ".previous")
    except OSError:
        pass
    return _write_atomic("\n".join(lines) + "\n")


def _adopt_legacy_files():
    """Move an older install's files out of the program folder, once.

    Everything a person owns used to live beside the program, which meant uninstalling threw
    it away. These moves are idempotent: they only happen when the destination is not there
    yet, so running them twice is harmless.
    """
    os.makedirs(DATA, exist_ok=True)

    for name, dst in (("dnsroute.toml", TOML), ("blocked-domains.txt", BLOCKED_FILE)):
        src = os.path.join(ROOT, name)
        if os.path.exists(src) and not os.path.exists(dst):
            try:
                shutil.move(src, dst)
            except OSError:
                pass

    # the tunnels: configs\\ was the old name, vpn\\ the newer one
    for name in ("vpn", "configs"):
        src = os.path.join(ROOT, name)
        if not os.path.isdir(src):
            continue
        dest = os.path.join(DATA, "vpn")
        try:
            if not os.path.exists(dest):
                shutil.move(src, dest)
            else:
                for entry in os.listdir(src):
                    shutil.move(os.path.join(src, entry), os.path.join(dest, entry))
                os.rmdir(src)
        except OSError:
            pass

    # logs and state move too: they live in the same folder now, and only they are removed
    # by an uninstall
    for name in ("logs", "state"):
        src = os.path.join(ROOT, name)
        if not os.path.isdir(src):
            continue
        dest = os.path.join(DATA, name)
        try:
            if not os.path.exists(dest):
                shutil.move(src, dest)
            else:
                for entry in os.listdir(src):
                    target = os.path.join(dest, entry)
                    if not os.path.exists(target):
                        shutil.move(os.path.join(src, entry), target)
                try:
                    os.rmdir(src)
                except OSError:
                    pass
        except OSError:
            pass

    # Whatever is left of the old folders goes, so the program folder holds only the program.
    # A file that also exists in the new place is the copy that was moved, and the new one
    # wins: the old one can only be stale.
    for name in ("logs", "state", "vpn", "configs"):
        leftover = os.path.join(ROOT, name)
        if not os.path.isdir(leftover):
            continue
        for entry in os.listdir(leftover):
            old_path = os.path.join(leftover, entry)
            if os.path.exists(os.path.join(DATA, name, entry)):
                try:
                    if os.path.isdir(old_path):
                        shutil.rmtree(old_path, ignore_errors=True)
                    else:
                        os.remove(old_path)
                except OSError:
                    pass
        try:
            os.rmdir(leftover)      # only succeeds when it is empty, which is the point
        except OSError:
            pass
    stale_list = os.path.join(ROOT, "blocked-domains.txt")
    if os.path.exists(stale_list) and os.path.exists(BLOCKED_FILE):
        try:
            os.remove(stale_list)
        except OSError:
            pass
    stale_toml = os.path.join(ROOT, "dnsroute.toml")
    if os.path.exists(stale_toml) and os.path.exists(TOML):
        try:
            os.remove(stale_toml)
        except OSError:
            pass


def _import_legacy_ini():
    """Bring a 1.3.x dnsroute.ini in as settings, then remove it.

    It is looked for in both places it has lived: inside the program folder (where a checkout
    keeps it) and beside it (the pre-bin layout, where an install from 1.3 put it). Values are
    renamed through RENAMES on the way in - this runs before reconcile(), so a name this version
    no longer uses has to be mapped here or it lands as a dead key and is deleted unread.
    """
    for path in (LEGACY_INI, LEGACY_INI_OLD):
        if not os.path.exists(path):
            continue
        ini, section = {}, None
        try:
            with open(path, encoding="utf-8-sig") as f:   # Notepad writes a BOM
                for raw in f:
                    line = raw.strip()
                    if not line or line[0] in ";#":
                        continue
                    if line.startswith("[") and line.endswith("]"):
                        section = line[1:-1].strip().lower()
                        continue
                    if "=" in line and section:
                        k, v = line.split("=", 1)
                        # ; and # both open a comment in a file a person edits by hand
                        v = v.split(";")[0].split("#")[0].strip()
                        ini["%s.%s" % (section, k.strip().lower())] = v
        except OSError:
            pass
        for name, value in ini.items():
            if name == "vpn.dir" and not value:
                continue
            set_value(dict(RENAMES).get(name, name), value)
        try:
            os.remove(path)
        except OSError:
            pass


def migrate():
    """Carry an older install's settings over, once, then remove what held them.

    Two older shapes exist: the flag files in state\\, and the dnsroute.ini that replaced
    them. Both are read here so an upgrade keeps whatever was set. The vpn folder is
    deliberately not carried over: it was written by an installer that guessed at Downloads,
    and a folder dnsroute never told anybody about is not a setting.
    """
    _adopt_legacy_files()
    ensure_file()
    # the ini goes in before reconcile(): a value that arrived under a name this version renamed
    # has to be renamed by the same pass, or it lands as a dead key the next reconcile deletes -
    # which is exactly how a 1.3.0 install lost its learn setting
    _import_legacy_ini()
    # settings this version added, renamed or dropped: the file a person reads has to be the
    # file this version actually reads, or the next edit in it will be to a setting that
    # does nothing
    reconcile()

    # the flags were moved into DATA by _adopt_legacy_files a moment ago, so that is where they
    # are now; looking under ROOT found nothing, and a paused install came back routing
    for rel, name, value in LEGACY_FLAGS:
        flag = os.path.join(DATA, rel)
        if os.path.exists(flag):
            set_value(name, value)
            try:
                os.remove(flag)
            except OSError:
                pass

    mode = os.path.join(DATA, "state", "vpn.mode")
    if os.path.exists(mode):
        try:
            with open(mode, encoding="utf-8") as f:
                name = f.read().strip()
            if name:
                set_value("vpn.config", name)
            os.remove(mode)
        except OSError:
            pass

    # the folder a tunnel lives in used to be recorded in its own file, which was deleted
    # unread: read it first, then it can go
    old_dir = os.path.join(DATA, "state", "vpn-dir.txt")
    if os.path.exists(old_dir):
        try:
            with open(old_dir, encoding="utf-8-sig") as f:
                folder = (f.read().strip().splitlines() or [""])[0].strip()
            if folder:
                set_value("vpn.dir", folder)
        except OSError:
            pass
        try:
            os.remove(old_dir)
        except OSError:
            pass

    # a folder that is not there cannot hold a tunnel, and the 1.3 template named one the
    # installer no longer makes: point at the folder that exists rather than at nothing
    folder = get("vpn.dir") or "vpn"
    if (not os.path.isabs(folder)
            and not os.path.isdir(os.path.join(DATA, folder))
            and os.path.isdir(os.path.join(DATA, "vpn"))):
        set_value("vpn.dir", "vpn")
        _log("vpn.dir pointed at %r, which does not exist; using vpn" % folder)

    # the hand-set value used to be kept in its own file that nothing read. It belongs in
    # instant.json, which is what pause and uninstall restore from.
    manual = os.path.join(DATA, "state", "manual-dns.txt")
    if os.path.exists(manual):
        try:
            with open(manual, encoding="utf-8") as f:
                hand = [s.strip() for s in f.read().replace(",", " ").split() if s.strip()]
            if hand:
                state_file = os.path.join(DATA, "state", "instant.json")
                current = {}
                try:
                    with open(state_file, encoding="utf-8") as f:
                        current = json.load(f)
                except (OSError, ValueError):
                    pass
                current["servers"] = hand
                # whether going back to it is safe, decided the same way instant.py does but
                # without the gateway probe: the ISP resolver and the block-page addresses
                bad = set()
                for name in ("isp-dns.txt",):
                    try:
                        with open(os.path.join(DATA, "state", name), encoding="utf-8") as f:
                            bad.update(x.strip() for x in f if x.strip())
                    except OSError:
                        pass
                try:
                    with open(BLOCKED_FILE, encoding="utf-8"):
                        pass
                    with open(os.path.join(BIN, "known_block_ips.txt"), encoding="utf-8") as f:
                        for line in f:
                            parts = line.split()
                            if parts and parts[0][:1].isdigit():
                                bad.add(parts[0])
                except OSError:
                    pass
                current["safe"] = not any(s in bad for s in hand)
                os.makedirs(os.path.dirname(state_file), exist_ok=True)
                with open(state_file, "w", encoding="utf-8") as f:
                    json.dump(current, f, indent=2)
            os.remove(manual)
        except OSError:
            pass

    # flags that settings replaced, left behind by an older install
    for rel in ("state/preflight.on", "state/precheck.on", "state/record.off",
                "state/listed-only.on", "state/bypass.off", "state/vpn-force.on"):
        stale = os.path.join(DATA, rel)
        if os.path.exists(stale):
            try:
                os.remove(stale)
            except OSError:
                pass

    # the module was called preflight; its state file and log follow it
    for old_name, new_name in (("preflight.json", "learn.json"), ("preflight.log", "learn.log")):
        src = os.path.join(DATA, "state", old_name)
        if not os.path.exists(src):
            src = os.path.join(DATA, "logs", old_name)
        dst = os.path.join(DATA, "state", new_name) if new_name.endswith(".json") else os.path.join(DATA, "logs", new_name)
        if os.path.exists(src) and not os.path.exists(dst):
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.move(src, dst)
            except OSError:
                pass

    # the evidence log moved from state\\ to logs\\, where the other records live
    kinds_old = os.path.join(DATA, "state", "blocked-kinds.txt")
    kinds_new = os.path.join(DATA, "logs", "blocked-kinds.txt")
    if os.path.exists(kinds_old) and not os.path.exists(kinds_new):
        try:
            os.makedirs(os.path.dirname(kinds_new), exist_ok=True)
            shutil.move(kinds_old, kinds_new)
        except OSError:
            pass


def vpn_dir(values=None):
    values = values if values is not None else load()
    path = get("vpn.dir", values) or "vpn"
    return path if os.path.isabs(path) else os.path.join(DATA, path)


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="read or change dnsroute.toml")
    ap.add_argument("key", nargs="?", help="section.key, e.g. route.scope")
    ap.add_argument("value", nargs="?", help="new value")
    ap.add_argument("--json", action="store_true", help="print every setting as json")
    ap.add_argument("--reconcile", action="store_true",
                    help="bring the file up to this version's settings and print what changed")
    # unknown flags are the overrides themselves (--scope=all), which load() understands
    a, _ = ap.parse_known_args()

    if a.reconcile:
        changes = reconcile(verbose=True)
        if not changes:
            print("already up to date")
    elif a.json:
        print(json.dumps(load(), indent=2))
    elif a.key and a.value is not None:
        print("%s = %s" % (a.key, a.value) if set_value(a.key, a.value) else "could not write")
    elif a.key:
        print(get(a.key))
    else:
        with open(TOML, encoding="utf-8") as f:
            print(f.read(), end="")
