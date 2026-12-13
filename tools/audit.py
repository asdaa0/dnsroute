"""audit - the facts a whole-folder review needs, gathered without changing anything.

    python tools\\audit.py            report to the console
    python tools\\audit.py --json     the same facts as json, to diff one run against the next
    python tools\\audit.py --release  the same, plus the publish gate: missing licence, no remote,
                                     personal paths in tracked files, settings the live file lost

Read-only: it opens files, runs the test suite, asks git what is tracked, and writes nothing.
What it cannot judge - whether a screen reads well, whether a rule is correct, whether an
upgrade over a real install leaves the machine healthy - is listed in docs\\AUDIT.md, because
those need a person or a running install, not a script.
"""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", "releases", "vendor", "data", "logs", "state", "__pycache__", "tests"}

# Files that are deliberately not in the payload, so the check below only fires on the ones
# nobody has decided about. Prefixes are folders that are dev-only as a whole.
DEV_ONLY = {
    ".gitignore", ".hermes.md", "README.md", "VERSION", "blocked-domains.txt",
    "dnscrypt-proxy.toml", "known_block_ips.txt", "dnsroute.bat", "setup.cmd", "uninstall.cmd",
    "docs/STATE.md", "docs/AUDIT.md", "docs/TESTING.md", "docs/DECISIONS.md",  # generated after an audit
    "tools/audit.py", "tools/build-release.py", "tools/probe-suffix.ps1",
    "tools/console-preview.ps1",
    "vendor/dcp.zip", "vendor/resolvers.md",
    # the loop: a linter config and a CI workflow are development scaffolding, never shipped
    "pyproject.toml", "PSScriptAnalyzerSettings.psd1",
    # the bootstrap a one-line install fetches, the changelog, and the line-ending rules:
    # none of them belong inside the zip
    "install.ps1", "CHANGELOG.md", ".gitattributes",
}
DEV_ONLY_PREFIXES = ("tests/", "state/", ".github/", "audit/")   # tests, measurements, CI, audit output

STALE_WORDS = [
    ("preflight", "renamed to learn"),
    ("netcheck", "renamed to nettest"),
    ("Reload settings", "there is no such menu item; a save applies itself"),
    ("listed-only.on", "flag file replaced by route.scope"),
    ("record.off", "flag file replaced by background.record"),
    ("bypass.off", "flag file replaced by route.dns"),
    ("vpn-force.on", "flag file replaced by vpn.show"),
    ("dnsroute.ini", "replaced by dnsroute.toml"),
]

SECRET_PATTERNS = [
    (r"sk-[A-Za-z0-9]{16,}", "an API key"),
    (r"ghp_[A-Za-z0-9]{20,}", "a GitHub token"),
    (r"AKIA[0-9A-Z]{16}", "an AWS key id"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "a private key"),
    (r"(?i)\b(password|passwd|secret|api[_-]?key)\s*[:=]\s*[\"'][^\"']{6,}", "a credential"),
]


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def text_files():
    for dirpath, dirnames, names in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in names:
            if name.endswith((".py", ".ps1", ".bat", ".cmd", ".md", ".toml", ".txt")):
                yield os.path.join(dirpath, name)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def git(*args):
    try:
        out = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)
        return out.stdout
    except OSError:
        return ""


def build_list():
    """The payload build-release.py would copy, read from the script itself."""
    path = os.path.join(ROOT, "tools", "build-release.py")
    spec = importlib.util.spec_from_file_location("build_release", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_payload(findings):
    mod = build_list()
    for name in mod.FILES:
        if not os.path.exists(os.path.join(ROOT, name.replace("/", os.sep))):
            findings.append(("fail", "payload", "missing from disk: " + name))
    for name in mod.TREES:
        if not os.path.isdir(os.path.join(ROOT, name.replace("/", os.sep))):
            findings.append(("fail", "payload", "missing tree: " + name))
    tracked = [p for p in git("ls-files").splitlines() if p]
    shipped = set(mod.FILES) | set(mod.ROOT_FILES) | set(mod.DEFAULTS)
    for tree in mod.TREES:
        shipped |= set(p for p in tracked if p.startswith(tree + "/"))
    for d in mod.DIRS:
        shipped |= set(p for p in tracked if p.startswith(d + "/"))
    for name in tracked:
        if name in shipped or name in DEV_ONLY:
            continue
        if any(name.startswith(p) for p in DEV_ONLY_PREFIXES):
            continue
        findings.append(("warn", "payload", "tracked but neither shipped nor listed as dev-only: " + name))
    findings.append(("ok", "payload", "%d files ship, %d tracked" % (len(mod.FILES), len(tracked))))


def check_dead_code(findings):
    names = {}
    for name in os.listdir(os.path.join(ROOT, "scripts")):
        if not name.endswith(".py"):
            continue
        src = read(os.path.join(ROOT, "scripts", name))
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            findings.append(("fail", "code", "%s does not parse: %s" % (name, e)))
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
                names[node.name] = name
    corpus = "\n".join(read(p) for p in text_files())
    for name, where in sorted(names.items()):
        if len(re.findall(r"\b%s\b" % re.escape(name), corpus)) <= 1:
            findings.append(("warn", "code", "%s.%s is defined and never named again" % (where, name)))
    findings.append(("ok", "code", "%d public functions and classes checked" % len(names)))


# A renamed thing is supposed to appear in the migration code that carries it forward, so only
# the text a person reads is checked: the docs, the command line's own help, and the tray menu.
USER_FACING = ["README.md", "docs/TESTING.md", "docs/ARCHITECTURE.md", "dnsroute.bat",
               "setup.cmd", "uninstall.cmd", "tools/tray.ps1"]


def check_stale_words(findings):
    hits = 0
    for name in USER_FACING:
        body = read(os.path.join(ROOT, name))
        for word, why in STALE_WORDS:
            n = len(re.findall(re.escape(word), body))
            if n:
                hits += n
                findings.append(("warn", "words", "%s: %s x%d (%s)" % (name, word, n, why)))
    findings.append(("ok" if not hits else "warn", "words", "%d stale names in user-facing text" % hits))


def check_secrets(findings):
    hits = 0
    for path in text_files():
        body = read(path)
        for pattern, what in SECRET_PATTERNS:
            if re.search(pattern, body):
                hits += 1
                findings.append(("fail", "secrets", "%s looks like it holds %s" % (rel(path), what)))
    findings.append(("ok" if not hits else "fail", "secrets", "%d findings" % hits))


def check_weight(findings):
    big = []
    for path in git("ls-files").splitlines():
        full = os.path.join(ROOT, path)
        if os.path.isfile(full) and os.path.getsize(full) > 512 * 1024:
            big.append((path, os.path.getsize(full)))
    for path, size in big:
        findings.append(("info", "weight", "%s is %.1f MB" % (path, size / 1e6)))
    findings.append(("ok", "weight", "%d tracked files over 512 KB" % len(big)))


def check_docs_commands(findings):
    bat = read(os.path.join(ROOT, "dnsroute.bat"))
    verbs = set(re.findall(r'if /i "%~1"=="([a-z-]+)"', bat))
    documented = set()
    for doc in ("README.md", "docs/TESTING.md", "docs/STATE.md", "docs/ARCHITECTURE.md"):
        documented |= set(re.findall(r"dnsroute\.bat\s+([a-z-]+)", read(os.path.join(ROOT, doc))))
    documented.discard("install")  # documented as setup.cmd's job too
    for verb in sorted(documented - verbs):
        findings.append(("warn", "docs", "docs mention `dnsroute.bat %s`, which is not a verb" % verb))
    findings.append(("ok", "docs", "%d verbs implemented, %d mentioned" % (len(verbs), len(documented))))


def check_task_symmetry(findings):
    finish = read(os.path.join(ROOT, "tools", "finish-setup.ps1"))
    made = set(re.findall(r'"(dnsroute-[a-z-]+)"', finish))
    removed = set(re.findall(r'"(dnsroute-[a-z-]+)"', read(os.path.join(ROOT, "tools", "uninstall.ps1"))))
    for name in sorted(made - removed):
        findings.append(("warn", "tasks", "%s is registered but never removed" % name))
    for name in sorted(removed - made):
        findings.append(("info", "tasks", "%s is removed but not registered by finish-setup" % name))
    findings.append(("ok", "tasks", "%d registered, %d removed" % (len(made), len(removed))))


def drift_line(line):
    """A line that describes drift is not drift. The state doc's punch list quotes old names."""
    return bool(re.search(r"still|no longer|used to|renamed|stale|does not exist|nothing named|replaced by",
                          line, re.I))


def doc_files():
    names = ["README.md", ".hermes.md"]
    docs = os.path.join(ROOT, "docs")
    if os.path.isdir(docs):
        names += ["docs/" + n for n in sorted(os.listdir(docs)) if n.endswith(".md")]
    return [n for n in names if os.path.exists(os.path.join(ROOT, n.replace("/", os.sep)))]


def version_key(name):
    """v1.10.0 sorts after v1.9.0; a plain string sort puts it before. A public numbering reset
    (1.6.5 -> 0.9.0) makes the two disagree completely, so compare the numbers."""
    try:
        return tuple(int(x) for x in name.lstrip("vV").split("."))
    except ValueError:
        return (0,)


def newest_release():
    rel = os.path.join(ROOT, "releases")
    entries = [n for n in os.listdir(rel)] if os.path.isdir(rel) else []
    return max(entries, key=version_key) if entries else None


def check_version(findings):
    version = read(os.path.join(ROOT, "VERSION")).strip()
    if not version:
        findings.append(("fail", "version", "VERSION is empty or missing"))
        return
    # the build that has to exist is the one for this VERSION. "The newest folder" is a
    # different question: after a numbering reset it is a stale build of an older line.
    built = os.path.join(ROOT, "releases", "v" + version)
    if not os.path.isdir(built):
        findings.append(("info", "version", "nothing built in releases/v%s yet" % version))

    newest = newest_release()
    state = read(os.path.join(ROOT, "docs", "STATE.md"))
    for i, line in enumerate(state.splitlines(), 1):
        if re.search(r"snapshot|VERSION\s*=", line, re.I):
            for found in re.findall(r"\b\d+\.\d+\.\d+\b", line):
                if found != version:
                    findings.append(("warn", "version",
                                     "docs/STATE.md:%d says %s, VERSION is %s" % (i, found, version)))
        stops = re.search(r"releases\\?[`' ]*stops at v?(\d+\.\d+\.\d+)", line)
        if stops and newest and version_key("v" + stops.group(1)) != version_key(newest):
            findings.append(("warn", "version",
                             "docs/STATE.md:%d says releases/ stops at v%s; newest is %s"
                             % (i, stops.group(1), newest)))
    findings.append(("ok", "version", "VERSION %s, newest release %s" % (version, newest or "none")))


def check_paths(findings):
    """Every scripts/x.py, tools/x.ps1, assets/x.png a doc names has to be on disk.

    The folder comes from the match, never from the extension: tools/build-release.py checked
    under scripts/ invents a finding that is not there.
    """
    pattern = re.compile(r"\b(scripts|tools|assets|vendor|tests)[\\/]([\w.-]+\.(?:py|ps1|bat|cmd|md|toml|txt|ico|png|svg))")
    checked = 0
    for doc in doc_files():
        for i, line in enumerate(read(os.path.join(ROOT, doc.replace("/", os.sep))).splitlines(), 1):
            if drift_line(line):
                continue
            for folder, name in pattern.findall(line):
                checked += 1
                if not os.path.exists(os.path.join(ROOT, folder, name)):
                    findings.append(("warn", "paths", "%s:%d names %s/%s, which does not exist"
                                     % (doc, i, folder, name)))
    findings.append(("ok", "paths", "%d referenced paths checked" % checked))


def check_settings(findings):
    """DEFAULTS is the only place a setting is declared. The live file has to hold all of them."""
    try:
        tree = ast.parse(read(os.path.join(ROOT, "scripts", "config.py")))
    except SyntaxError as e:
        findings.append(("fail", "settings", "scripts/config.py does not parse: %s" % e))
        return
    declared = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "DEFAULTS" for t in node.targets):
            try:
                declared = ast.literal_eval(node.value)
            except ValueError:
                pass
    if not declared:
        findings.append(("warn", "settings", "could not read DEFAULTS from scripts/config.py"))
        return
    keys = ["%s.%s" % (row[0], row[1]) for row in declared if len(row) >= 3]

    live = subprocess.run([sys.executable, os.path.join("scripts", "config.py"), "--json"],
                          cwd=ROOT, capture_output=True, text=True)
    if live.returncode:
        findings.append(("fail", "settings", "config.py --json failed (exit %d)" % live.returncode))
    else:
        try:
            present = json.loads(live.stdout[live.stdout.index("{"):])
        except (ValueError, IndexError):
            findings.append(("warn", "settings", "config.py --json did not return json"))
            present = {}
        for key in keys:
            if key not in present:
                findings.append(("warn", "settings",
                                 "%s is declared but missing from the live file; reconcile did not add it" % key))

    blob = "\n".join(read(os.path.join(ROOT, d.replace("/", os.sep))) for d in doc_files())
    named = 0
    for key in keys:
        if key in blob or key.split(".")[-1] in blob:
            named += 1
        else:
            findings.append(("warn", "settings", "%s is declared but named nowhere in the docs" % key))
    findings.append(("ok", "settings", "%d declared, %d in the live file, %d named in docs"
                     % (len(keys), len(present), named)))


def check_release_artifact(findings):
    """The zip that ships has to say the same version as the tree it was built from."""
    version = read(os.path.join(ROOT, "VERSION")).strip()
    # the artifact for this version, not "the newest folder": after a numbering reset the
    # newest folder is a build of the old line and says nothing about this tree
    newest = "v" + version
    folder = os.path.join(ROOT, "releases", newest)
    if not os.path.isdir(folder):
        findings.append(("info", "release", "no build for %s yet; nothing to compare" % newest))
        return
    zips = [n for n in os.listdir(folder) if n.endswith(".zip")] if os.path.isdir(folder) else []
    if not zips:
        findings.append(("warn", "release", "releases/%s holds no zip" % newest))
        return
    zpath = os.path.join(folder, zips[0])
    try:
        with zipfile.ZipFile(zpath) as z:
            names = z.namelist()
            inner = [n for n in names if n.endswith("/bin/VERSION") or n == "bin/VERSION"]
            if not inner:
                findings.append(("fail", "release", "%s has no bin/VERSION" % zips[0]))
            else:
                shipped = z.read(inner[0]).decode("ascii", "replace").strip()
                if shipped != version:
                    findings.append(("warn", "release", "%s ships VERSION %s, the tree is %s"
                                     % (zips[0], shipped, version)))
            for required in ("setup.cmd", "dnsroute.bat", "uninstall.cmd"):
                if not any(n.endswith("/" + required) or n == required for n in names):
                    findings.append(("fail", "release", "%s is missing %s at its root"
                                     % (zips[0], required)))
    except (OSError, zipfile.BadZipFile) as e:
        findings.append(("fail", "release", "%s will not open: %s" % (zips[0], e)))
        return
    findings.append(("ok", "release", "%s: %d entries, version %s" % (zips[0], len(names), version)))


def check_tests(findings):
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                          cwd=ROOT, capture_output=True, text=True)
    output = (proc.stderr or "") + (proc.stdout or "")
    tail = [l for l in output.strip().splitlines() if l.strip()][-1:] or [""]
    if proc.returncode:
        findings.append(("fail", "tests", "the suite fails (exit %d): %s" % (proc.returncode, tail[0])))
    else:
        findings.append(("ok", "tests", tail[0] or "passed"))


PERSONAL_PATHS = [r"[A-Za-z]:\\+Users\\+[A-Za-z]", r"/c/Users/[A-Za-z]", r"/home/[A-Za-z]"]


def check_publish(findings, gate):
    """What a public repository needs that a working checkout does not. --release makes it fatal."""
    hard = "fail" if gate else "warn"
    licences = [n for n in os.listdir(ROOT)
                if n.upper().startswith(("LICENSE", "LICENCE", "COPYING"))]
    if not licences:
        findings.append((hard, "publish", "no LICENSE at the root; a posted repo needs one chosen"))
    if not git("remote", "-v").strip():
        findings.append((hard, "publish", "no git remote; there is nowhere to push yet"))

    tracked = [p for p in git("ls-files").splitlines() if p]
    leaks = []
    for path in tracked:
        if not path.endswith((".py", ".ps1", ".bat", ".cmd", ".md", ".toml", ".txt", ".json")):
            continue
        body = read(os.path.join(ROOT, path.replace("/", os.sep)))
        for pattern in PERSONAL_PATHS:
            if re.search(pattern, body):
                leaks.append(path)
                break
    for path in leaks:
        findings.append(("fail", "publish", "%s holds an absolute path from this machine" % path))
    if not leaks:
        findings.append(("ok", "publish", "no absolute machine paths in %d tracked files" % len(tracked)))

    state_tracked = [p for p in git("ls-files", "state").splitlines() if p]
    if state_tracked:
        findings.append(("info", "publish", "%d file(s) under state/ are measurements of this machine "
                         "and would be public: %s" % (len(state_tracked), ", ".join(state_tracked))))

    deleted = sorted({p for p in git("log", "--all", "--diff-filter=D", "--name-only",
                                     "--pretty=format:").splitlines() if p.strip()})
    if deleted:
        findings.append(("info", "publish", "%d file(s) exist only in history, which stays public "
                         "after a push: %s" % (len(deleted), ", ".join(deleted[:6]))))

    seed = read(os.path.join(ROOT, "blocked-domains.txt"))
    names = [ln.split("#")[0].strip() for ln in seed.splitlines()]
    names = [n for n in names if n]
    if names:
        findings.append(("warn", "publish", "blocked-domains.txt ships as the seed list and is your own "
                         "list; decide whether it stays or a neutral default replaces it (%d names)"
                         % len(names)))
    for folder in ("vendor/dnscrypt-proxy/win64", "vendor/python"):
        full = os.path.join(ROOT, folder.replace("/", os.sep))
        if os.path.isdir(full) and not any(n.upper().startswith(("LICENSE", "LICENCE", "COPYING"))
                                           for n in os.listdir(full)):
            findings.append(("warn", "publish", "%s ships third-party binaries with no licence beside them"
                             % folder))
    if "licen" not in read(os.path.join(ROOT, "README.md")).lower():
        findings.append(("warn", "publish", "README never names a licence"))


def check_git_state(findings):
    """A dirty tree means the audit is looking at work in flight, not at a commit."""
    lines = [line for line in git("status", "--porcelain").splitlines() if line.strip()]
    if not lines:
        findings.append(("ok", "git", "tree is clean"))
        return
    # never strip the whole blob: the first line's leading space is part of its "XY" prefix
    paths = [line[3:] for line in lines]
    findings.append(("warn", "git", "%d uncommitted path(s); the report describes the working tree, "
                     "not a commit: %s" % (len(paths), ", ".join(paths[:6]))))
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    head = git("log", "-1", "--pretty=%h %s").strip()
    findings.append(("info", "git", "on %s at %s" % (branch or "?", head or "no commits")))


# --- method: the loop a change is verified in -----------------------------------------------
#
# Nothing below says a file is wrong. It says what evidence a change has before it reaches an
# install - because the install is where every other question in this report gets decided, and
# a release built to find out whether something works is a test that costs a UAC prompt.

def check_method(findings):
    """What the code is checked against without a person: tests, CI, linters, release cadence."""
    tests_dir = os.path.join(ROOT, "tests")
    files = sorted(n for n in os.listdir(tests_dir) if n.endswith(".py")) if os.path.isdir(tests_dir) else []
    corpus = "\n".join(read(os.path.join(tests_dir, n)) for n in files)
    count = len(re.findall(r"^\s+def test_", corpus, re.M))

    scripts = os.path.join(ROOT, "scripts")
    modules = sorted(n[:-3] for n in os.listdir(scripts) if n.endswith(".py"))
    untouched = [m for m in modules if not re.search(r"\b%s\b" % re.escape(m), corpus)]

    findings.append(("ok" if count and not untouched else "warn", "method",
                     "%d test(s) in %d file(s); %d of %d modules never named in one"
                     % (count, len(files), len(untouched), len(modules))))
    if untouched:
        findings.append(("warn", "method", "no test names: " + ", ".join(untouched)))
    if "dnsroute_lib" in untouched:
        findings.append(("warn", "method",
                         "dnsroute_lib decides which rules exist and has no test; every Windows call "
                         "in it goes through run_ps, so a fake table is the whole harness"))

    workflows = os.path.join(ROOT, ".github", "workflows")
    runs = [n for n in os.listdir(workflows)] if os.path.isdir(workflows) else []
    if runs:
        findings.append(("ok", "method", "%d workflow(s) in .github/workflows" % len(runs)))
    else:
        findings.append(("warn", "method", "no .github/workflows: the suite, audit.py --release and "
                         "the PowerShell analyser run only when a person remembers"))

    ps_lines = 0
    for dirpath, _, names in os.walk(os.path.join(ROOT, "tools")):
        ps_lines += sum(len(read(os.path.join(dirpath, n)).splitlines())
                        for n in names if n.endswith(".ps1"))
    linters = []
    if "[tool.ruff" in read(os.path.join(ROOT, "pyproject.toml")):
        linters.append("ruff")
    if os.path.exists(os.path.join(ROOT, "PSScriptAnalyzerSettings.psd1")):
        linters.append("PSScriptAnalyzer")
    if linters:
        findings.append(("ok", "method", "linters configured: " + ", ".join(linters)))
    else:
        findings.append(("warn", "method", "no linter config for %d lines of PowerShell: the "
                         "failures this project already documents are rules a linter can hold"
                         % ps_lines))

    rel = os.path.join(ROOT, "releases")
    by_day = {}
    if os.path.isdir(rel):
        for name in sorted(os.listdir(rel)):
            full = os.path.join(rel, name)
            if os.path.isdir(full):
                day = time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(full)))
                by_day.setdefault(day, []).append(name)
    for day in sorted(by_day):
        names = by_day[day]
        if len(names) > 3:
            findings.append(("warn", "method", "%d builds on %s (%s to %s): the release pipeline "
                             "is the development loop; robocopy the tree and restart the tasks"
                             % (len(names), day, names[0], names[-1])))
    findings.append(("ok", "method", "%d release(s) over %d day(s)"
                     % (sum(len(v) for v in by_day.values()), len(by_day))))


# --- the audit folder ---------------------------------------------------------------------
#
# The audit writes pages, not a wall of chat: audit\<date>\index.html is the only file a person
# has to open, preflight.html is the deterministic report, and decisions.html is every choice
# that was made for them, to reconfirm. Self-contained on purpose - inline CSS, no external
# fonts or scripts - so the folder still opens in five years, offline, by double-click.

LEVEL_COLOR = {"fail": "#c0392b", "warn": "#b7791f", "ok": "#1e7b4d", "info": "#4a5568"}
LEVEL_ORDER = {"fail": 0, "warn": 1, "ok": 2, "info": 3}

CSS = """
:root{--bg:#fbfbfa;--fg:#1a202c;--muted:#5b6472;--line:#e2e0db;--card:#fff;--mono:ui-monospace,SFMono-Regular,Consolas,monospace}
@media (prefers-color-scheme:dark){:root{--bg:#16181d;--fg:#e6e6e6;--muted:#9aa3b2;--line:#2b2f38;--card:#1d2027}}
*{box-sizing:border-box}
body{margin:0;padding:2.2rem 1.4rem 4rem;background:var(--bg);color:var(--fg);
     font:15px/1.55 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
main{max-width:60rem;margin:0 auto}
h1{font-size:1.5rem;margin:0 0 .2rem}
h2{font-size:1.05rem;margin:2rem 0 .6rem;padding-bottom:.35rem;border-bottom:1px solid var(--line)}
.sub{color:var(--muted);font-size:.9rem;margin:0 0 1.4rem}
.pill{display:inline-block;padding:.05rem .5rem;border-radius:999px;font-size:.75rem;font-weight:600;
      color:#fff;letter-spacing:.02em}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:8px}
td,th{padding:.5rem .65rem;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;font-size:.9rem}
tr:last-child td{border-bottom:0}
th{font-size:.75rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}
code{font-family:var(--mono);font-size:.86em}
.counts{display:flex;gap:1.6rem;margin:1rem 0 0}
.counts div{font-size:1.6rem;font-weight:700}
.counts span{display:block;font-size:.75rem;font-weight:500;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:1rem 1.1rem;margin:.8rem 0}
.card h3{font-size:1rem;margin:0 0 .5rem}
.card dl{margin:0;display:grid;grid-template-columns:5.5rem 1fr;gap:.25rem .8rem;font-size:.9rem}
.card dt{color:var(--muted);font-size:.78rem;text-transform:uppercase;letter-spacing:.05em;padding-top:.15rem}
.card dd{margin:0}
.verdict{display:flex;gap:1rem;margin:.7rem 0 0;font-size:.85rem}
.verdict label{display:flex;gap:.3rem;align-items:center;cursor:pointer}
.actions{margin:1.6rem 0 0;display:flex;gap:.6rem;align-items:center;flex-wrap:wrap}
button{font:inherit;padding:.45rem .9rem;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button:hover{border-color:var(--muted)}
textarea{width:100%;min-height:7rem;margin-top:.8rem;font-family:var(--mono);font-size:.82rem;
         background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:.6rem}
nav a{color:var(--fg);margin-right:1rem;font-size:.9rem}
.note{color:var(--muted);font-size:.85rem}
"""


def _page(title, body, extra=""):
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>%s</title><style>%s</style>%s</head><body><main>%s</main></body></html>\n"
            % (title, CSS, extra, body))


def _pill(level):
    return '<span class="pill" style="background:%s">%s</span>' % (
        LEVEL_COLOR.get(level, "#4a5568"), level)


def _findings_table(findings):
    rows = []
    for level, area, detail in sorted(findings, key=lambda f: (LEVEL_ORDER[f[0]], f[1])):
        rows.append("<tr><td>%s</td><td><code>%s</code></td><td>%s</td></tr>"
                    % (_pill(level), area, _esc(detail)))
    return ("<table><tr><th>Level</th><th>Area</th><th>What was found</th></tr>%s</table>"
            % "".join(rows))


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _rich(text):
    """Escape, then turn `backticks` into code - the register is written in markdown."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", _esc(text))


def parse_decisions():
    """docs/DECISIONS.md -> [{id, title, what, why, cost, reverse, where, verdict}].

    Verdicts are one line per state under a `## Verdicts` heading - "- **discuss** D10, D11" -
    and everything not named there is keep. A per-entry `- **verdict:** x` wins over that.
    """
    path = os.path.join(ROOT, "docs", "DECISIONS.md")
    if not os.path.exists(path):
        return []
    out, current, last, verdicts = [], None, None, {}
    for raw in read(path).splitlines():
        line = raw.rstrip()
        if line.startswith("## "):
            if current:
                out.append(current)
            head = line[3:].strip()
            ident, _, title = head.partition(" - ")
            ident = ident.strip()
            # a prose heading is not a decision: the verdicts block and the intro live here too
            if not re.match(r"^D\d+$", ident):
                current, last = None, None
                continue
            current = {"id": ident, "title": title.strip() or head, "verdict": "",
                       "what": "", "why": "", "cost": "", "reverse": "", "where": ""}
            last = None
            continue
        m = re.match(r"^- \*\*(keep|change|discuss)\*\*(.*)$", line)
        if m:
            for ident in re.findall(r"D\d+", m.group(2)):
                verdicts[ident] = m.group(1)
            continue
        if not current:
            continue
        if line.startswith("- **"):
            field, _, value = line[4:].partition(":**")
            field = field.strip().lower()
            if field in current:
                current[field] = value.strip()
                last = field
            else:
                last = None
            continue
        # a field wraps onto indented lines: keep reading it, or the page shows half a sentence
        if last and line.startswith(" ") and line.strip():
            current[last] = (current[last] + " " + line.strip()).strip()
        elif not line.strip():
            last = None
    if current:
        out.append(current)
    for d in out:
        d["verdict"] = d["verdict"] or verdicts.get(d["id"], "keep")
    return out


def write_html(folder, findings, gate):
    """index.html + preflight.html + decisions.html + findings.json under folder."""
    os.makedirs(folder, exist_ok=True)
    version = read(os.path.join(ROOT, "VERSION")).strip() or "?"
    head = git("log", "-1", "--pretty=%h %s").strip() or "no commits"
    dirty = bool([l for l in git("status", "--porcelain").splitlines() if l.strip()])
    counts = {k: sum(1 for f in findings if f[0] == k) for k in LEVEL_ORDER}
    decisions = parse_decisions()

    verdict = ("nothing blocks a release" if counts["fail"] == 0 and gate
               else "not a release check - run with --release" if not gate
               else "%d hard failure(s)" % counts["fail"])

    sha = head.split(" ")[0] if head else "?"
    subject = head[len(sha):].strip()
    worst = sorted(findings, key=lambda f: (LEVEL_ORDER[f[0]], f[1]))[:8]
    index = _page("dnsroute audit",
                  "<h1>dnsroute audit</h1>"
                  "<p class=\"sub\">version %s &middot; <code>%s</code>%s &middot; %s</p>"
                  "<p class=\"note\">%s</p>"
                  "<nav><a href=\"preflight.html\">preflight</a>%s"
                  "<a href=\"findings.json\">findings.json</a></nav>"
                  "<div class=\"counts\">"
                  "<div style=\"color:%s\">%d<span>fail</span></div>"
                  "<div style=\"color:%s\">%d<span>warn</span></div>"
                  "<div style=\"color:%s\">%d<span>ok</span></div>"
                  "<div style=\"color:%s\">%d<span>info</span></div></div>"
                  "<h2>Verdict</h2><p>%s</p>"
                  "<h2>Worst first</h2>%s"
                  "<p class=\"note\"><a href=\"preflight.html\">the whole report</a></p>"
                  "<h2>Not checked here</h2>"
                  "<p class=\"note\">Whether a screen reads well, whether a rule is right, whether an "
                  "upgrade over a real install leaves the machine healthy, whether a log grows without "
                  "bound in practice. Those are the manual passes in docs/AUDIT.md.</p>"
                  % (_esc(version), _esc(sha), " (working tree dirty)" if dirty else "",
                     "release gate" if gate else "ordinary run", _esc(subject),
                     ("<a href=\"decisions.html\">decisions (%d)</a>" % len(decisions)) if decisions else "",
                     LEVEL_COLOR["fail"], counts["fail"], LEVEL_COLOR["warn"], counts["warn"],
                     LEVEL_COLOR["ok"], counts["ok"], LEVEL_COLOR["info"], counts["info"],
                     _esc(verdict), _findings_table(worst)))

    preflight = _page("preflight",
                      "<h1>Preflight</h1><p class=\"sub\">the deterministic report, worst first</p>"
                      "<nav><a href=\"index.html\">index</a><a href=\"decisions.html\">decisions</a></nav>"
                      + _findings_table(findings))

    cards = []
    for d in decisions:
        v = d.get("verdict") or "keep"
        radio = "".join(
            "<label><input type=\"radio\" name=\"%s\" value=\"%s\"%s>%s</label>"
            % (_esc(d["id"]), opt, " checked" if opt == v else "", opt)
            for opt in ("keep", "change", "discuss"))
        cards.append(
            "<div class=\"card\"><h3>%s &mdash; %s %s</h3><dl>"
            "<dt>what</dt><dd>%s</dd><dt>why</dt><dd>%s</dd>"
            "<dt>cost</dt><dd>%s</dd><dt>reverse</dt><dd>%s</dd>"
            "<dt>where</dt><dd>%s</dd></dl>"
            "<div class=\"verdict\">%s</div></div>"
            % (_esc(d["id"]), _esc(d["title"]),
               '<span class="pill" style="background:%s">%s</span>'
               % ({"keep": "#1e7b4d", "change": "#b7791f", "discuss": "#4a5568"}.get(v, "#4a5568"), v),
               _rich(d["what"]), _rich(d["why"]),
               _rich(d["cost"]), _rich(d["reverse"]), _rich(d["where"]), radio))

    script = """
<script>
document.getElementById('collect').addEventListener('click', () => {
  const ids = [...document.querySelectorAll('.card h3')].map(h => h.textContent.split(' ')[0]);
  const lines = ids.map(id => {
    const picked = document.querySelector('input[name="' + id + '"]:checked');
    return id + ' ' + (picked ? picked.value : 'undecided');
  });
  const box = document.getElementById('out');
  box.value = lines.join('\\n');
  box.select();
  try { navigator.clipboard.writeText(box.value); } catch (e) {}
});
</script>"""

    decisions_page = _page("decisions",
                           "<h1>Decisions to reconfirm</h1>"
                           "<p class=\"sub\">every choice that was made for you while this was built - "
                           "not bugs, decisions. Keep, change or discuss each one.</p>"
                           "<nav><a href=\"index.html\">index</a><a href=\"preflight.html\">preflight</a></nav>"
                           "<div class=\"actions\"><button id=\"collect\">Copy verdicts</button>"
                           "<span class=\"note\">then paste them back into the chat</span></div>"
                           "<textarea id=\"out\" placeholder=\"D1 keep&#10;D2 change&#10;...\"></textarea>"
                           + "".join(cards), extra=script)

    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(index)
    with open(os.path.join(folder, "preflight.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(preflight)
    if decisions:   # the file is a post-audit deliverable; no file, no page, no dead link
        with open(os.path.join(folder, "decisions.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write(decisions_page)
    with open(os.path.join(folder, "findings.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"version": version, "commit": head, "dirty": dirty, "release_gate": gate,
                   "findings": [{"level": l, "area": a, "detail": d} for l, a, d in findings]},
                  f, indent=2)
    return folder


def _axis_page(ax):
    rows = []
    for f in ax["findings"]:
        status = (" <span class=\"pill\" style=\"background:#1e7b4d\">%s</span>" % _esc(f["status"])
                  if f.get("status") else "")
        rows.append(
            "<tr><td><code>%s</code></td><td>%s%s</td><td>%s%s</td><td>%s</td><td>%s</td></tr>"
            % (f["id"], _pill(f["severity"]), status, _rich(f["what"]),
               "" if f.get("verified") else " <span class=\"note\">(reported, not re-checked)</span>",
               _rich(f["evidence"]), _rich(f["fix"])))
    return _page(ax["title"],
                 "<h1>%s</h1><p class=\"sub\">%d finding(s) &middot; <a href=\"index.html\">back to the "
                 "audit</a></p><table><tr><th>id</th><th>level</th><th>finding</th><th>evidence</th>"
                 "<th>fix</th></tr>%s</table>"
                 % (_esc(ax["title"]), len(ax["findings"]), "".join(rows)))


def merge_axes(folder):
    """Turn axes.json (the judgment layer) into pages, and rewrite index.html around both layers."""
    path = os.path.join(folder, "axes.json")
    if not os.path.exists(path):
        print("no axes.json in %s" % folder)
        return False
    data = json.loads(read(path))
    # a finding can carry its own status, or be named in the run's "closed" list once a fix has
    # shipped; the list is how a later pass says "this one is done" without editing 30 entries
    closed_map = {}
    for batch in data.get("closed", []):
        for ident in batch.get("ids", []):
            closed_map[ident] = "fixed " + batch.get("version", "")
    merged = []
    for ax in data["axes"]:
        for f in ax["findings"]:
            f["status"] = f.get("status") or closed_map.get(f["id"], "")
        with open(os.path.join(folder, "axis-%s.html" % ax["name"]), "w", encoding="utf-8",
                  newline="\n") as fh:
            fh.write(_axis_page(ax))
        for f in ax["findings"]:
            merged.append((f["severity"], ax["name"], f))

    det = []
    det_path = os.path.join(folder, "findings.json")
    if os.path.exists(det_path):
        det = [(x["level"], "preflight", {"id": "", "what": x["detail"],
                                          "evidence": x["area"], "fix": ""})
               for x in json.loads(read(det_path))["findings"]]

    everything = det + merged
    # a finding with a status is closed: it stays on its axis page as the record, but it is not
    # in the punch list and it does not count against the verdict
    closed = [x for x in everything if x[2].get("status")]
    open_items = [x for x in everything if not x[2].get("status")]
    counts = {k: sum(1 for s, _, _ in open_items if s == k) for k in LEVEL_ORDER}
    order = {"fail": 0, "warn": 1, "info": 2}
    # rank is the author's impact judgement, set in axes.json; unranked findings sort after it
    worst = sorted(open_items, key=lambda x: (order.get(x[0], 3), x[2].get("rank", 999), x[1]))

    rows = "".join(
        "<tr><td>%s</td><td><code>%s</code></td><td>%s</td><td>%s</td></tr>"
        % (_pill(s), _esc(f["id"] or a), _rich(f["what"]), _rich(f["fix"]))
        for s, a, f in worst if s in ("fail", "warn"))

    axis_links = "".join(
        "<tr><td><a href=\"axis-%s.html\">%s</a></td><td>%d</td><td>%d</td></tr>"
        % (ax["name"], _esc(ax["title"]),
           sum(1 for f in ax["findings"] if f["severity"] == "fail"),
           sum(1 for f in ax["findings"] if f["severity"] == "warn"))
        for ax in data["axes"])

    verdict = (("not releasable: %d hard failure(s)" % counts["fail"]) if counts["fail"] else
               ("releasable with %d warning(s)" % counts["warn"]))
    if closed:
        verdict += " - %d finding(s) closed since the run: %s" % (
            len(closed), ", ".join(sorted(x[2]["id"] for x in closed if x[2]["id"])))

    body = ("<h1>dnsroute audit</h1>"
            "<p class=\"sub\">version %s &middot; <code>%s</code> &middot; %s</p>"
            "<nav><a href=\"preflight.html\">preflight</a>"
            "<a href=\"decisions.html\">decisions</a>"
            "<a href=\"findings.json\">findings.json</a></nav>"
            "<div class=\"counts\">"
            "<div style=\"color:%s\">%d<span>fail</span></div>"
            "<div style=\"color:%s\">%d<span>warn</span></div>"
            "<div style=\"color:%s\">%d<span>ok</span></div>"
            "<div style=\"color:%s\">%d<span>info</span></div></div>"
            "<h2>Verdict</h2><p>%s</p>"
            "<h2>The punch list, worst first</h2>"
            "<table><tr><th>level</th><th>id</th><th>finding</th><th>smallest fix</th></tr>%s</table>"
            "<h2>By axis</h2>"
            "<table><tr><th>axis</th><th>fail</th><th>warn</th></tr>%s</table>"
            "<h2>Not checked here</h2>"
            "<p class=\"note\">Whether a screen reads well, whether an upgrade over a real install "
            "leaves the machine healthy, whether a log grows without bound in practice, and whether "
            "the rules this program writes are the rules it should write. Those are the manual passes "
            "in docs/AUDIT.md.</p>"
            % (_esc(data.get("version", "?")), _esc(data.get("commit", "?")), _esc(data.get("run", "")),
               LEVEL_COLOR["fail"], counts["fail"], LEVEL_COLOR["warn"], counts["warn"],
               LEVEL_COLOR["ok"], counts["ok"], LEVEL_COLOR["info"], counts["info"],
               _esc(verdict), rows, axis_links))

    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_page("dnsroute audit", body))
    print("merged %d finding(s) into %s" % (len(everything), folder))
    return True


def main():
    findings = []
    gate = "--release" in sys.argv

    if "--merge" in sys.argv:
        # the judgment layer only: axes.json in, pages out, index rebuilt around both layers
        i = sys.argv.index("--merge")
        folder = sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(
            "audit", __import__("time").strftime("%Y-%m-%d"))
        folder = folder if os.path.isabs(folder) else os.path.join(ROOT, folder)
        return 0 if merge_axes(folder) else 1
    for check in (check_payload, check_dead_code, check_stale_words, check_secrets,
                  check_weight, check_docs_commands, check_task_symmetry, check_version,
                  check_paths, check_settings, check_release_artifact, check_tests,
                  check_method, check_git_state):
        try:
            check(findings)
        except Exception as e:                       # a broken check must not hide the others
            findings.append(("fail", "audit", "%s blew up: %s" % (check.__name__, e)))
    try:
        check_publish(findings, gate)
    except Exception as e:
        findings.append(("fail", "audit", "check_publish blew up: %s" % e))

    if "--json" in sys.argv:
        print(json.dumps([{"level": l, "area": a, "detail": d} for l, a, d in findings], indent=2))
        return 1 if gate and any(l == "fail" for l, _, _ in findings) else 0

    if "--html" in sys.argv:
        i = sys.argv.index("--html")
        folder = sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(
            "audit", __import__("time").strftime("%Y-%m-%d"))
        folder = folder if os.path.isabs(folder) else os.path.join(ROOT, folder)
        write_html(folder, findings, gate)
        print("wrote %s" % folder)
        # and still print the report: the folder is for reading later, the terminal for now

    order = {"fail": 0, "warn": 1, "ok": 2, "info": 3}
    for level, area, detail in sorted(findings, key=lambda f: (order[f[0]], f[1])):
        print("%-4s %-8s %s" % (level.upper(), area, detail))
    counts = {k: sum(1 for f in findings if f[0] == k) for k in order}
    print("\n%d fail, %d warn, %d ok, %d info" % (counts["fail"], counts["warn"], counts["ok"], counts["info"]))
    return 1 if counts["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
