"""Build a release: releases/v<version>/ holds the zip and the unpacked tree beside it.

    python tools\build-release.py

The payload is an explicit list, so a test script or a stray log cannot end up in a release
by accident. Nothing outside it is copied.
"""
import os
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "dnsroute"

# The root of the install is for a person: four things to double-click, the list they edit,
# and the folders they may open. Everything else goes under bin\ and is never touched.
ROOT_FILES = {"dnsroute.bat", "setup.cmd", "uninstall.cmd", "uninstall-clean.cmd", "tray.cmd", "README.md", "NOTICE", "LICENSE"}
# seeded into %APPDATA%\dnsroute on first install, never left in the program folder
DEFAULTS = {"blocked-domains.txt": "bin/defaults/blocked-domains.txt"}

FILES = [
    # what a user sees and double-clicks
    "dnsroute.bat", "setup.cmd", "uninstall.cmd", "uninstall-clean.cmd", "tray.cmd", "README.md", "NOTICE", "LICENSE", "VERSION",
    "dnscrypt-proxy.toml", "blocked-domains.txt", "known_block_ips.txt",
    # the machinery behind those three, one level down so the root stays readable
    "tools/setup.ps1", "tools/install.ps1", "tools/uninstall.ps1",
    "docs/ARCHITECTURE.md",
    "scripts/apply.py", "scripts/config.py", "scripts/dnsowner.py", "scripts/dnsroute_lib.py",
    "scripts/ensure.py", "scripts/instant.py",
    "scripts/kinds.py", "scripts/nettest.py", "scripts/learn.py", "scripts/speedtest.py",
    "scripts/update.py",
    "scripts/watcher.py", "scripts/vpn.py", "scripts/tray_host.py",
    "tools/paths.ps1", "tools/console.ps1", "tools/tray.ps1", "tools/report.ps1", "tools/testbrowser.ps1",
    "tools/watchers.ps1", "tools/finish-setup.ps1",
    "assets/bird.ico", "assets/bird-256.png",
    "assets/bird-tray-16.png", "assets/bird-tray-20.png", "assets/bird-tray-24.png",
    "assets/bird-tray-32.png", "assets/bird-tray-48.png",
    "vendor/dnscrypt-proxy/win64/dnscrypt-proxy.exe",
]
DIRS = ["vendor/dnscrypt-proxy/win64"]  # licences and any dlls that sit beside the exe
# copied whole: the embedded interpreter that makes the release installable with nothing
# else on the machine. Excluding it is what would turn this into "install Python first".
TREES = ["vendor/python"]


def target(rel):
    """Where a payload file lands: the root for the handful above, bin\\ for the rest."""
    if rel in ROOT_FILES:
        return rel.replace("/", os.sep)
    if rel in DEFAULTS:
        return DEFAULTS[rel].replace("/", os.sep)
    return os.path.join("bin", rel.replace("/", os.sep))


def version():
    with open(os.path.join(ROOT, "VERSION"), encoding="ascii") as f:
        return f.read().strip()


def build():
    ver = version()
    out = os.path.join(ROOT, "releases", "v" + ver)
    tree = os.path.join(out, "%s-%s" % (NAME, ver))
    zip_path = os.path.join(out, "%s-%s.zip" % (NAME, ver))

    if os.path.isdir(tree):
        try:
            shutil.rmtree(tree)
        except PermissionError:
            # a shell or editor is sitting inside the old output; a rename still works and
            # keeps this run from being blocked by it
            import time as _t
            os.rename(tree, tree + ".old-" + _t.strftime("%H%M%S"))
    os.makedirs(tree, exist_ok=True)

    copied = []
    for rel in FILES:
        src = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.exists(src):
            sys.exit("missing from the payload list: " + rel)
        dst = os.path.join(tree, target(rel))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(rel)

    # everything beside the dnscrypt-proxy binary (licence, any dll), never the whole vendor tree
    for d in DIRS:
        src_dir = os.path.join(ROOT, d.replace("/", os.sep))
        for entry in os.listdir(src_dir):
            low = entry.lower()
            if low.startswith("example-"):
                continue  # dnscrypt-proxy's sample configs are not part of this install
            # a licence has no extension, and a binary shipped without one is not distributable
            is_licence = low.startswith(("license", "licence", "copying", "notice"))
            if not is_licence and not low.endswith((".exe", ".dll", ".txt", ".md", ".license")):
                continue
            rel = d + "/" + entry
            if rel in copied:
                continue
            dst = os.path.join(tree, target(rel))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(src_dir, entry), dst)
            copied.append(rel)

    for tree_rel in TREES:
        src_dir = os.path.join(ROOT, tree_rel.replace("/", os.sep))
        if not os.path.isdir(src_dir):
            sys.exit("missing bundled tree: " + tree_rel)
        for dirpath, _, names in os.walk(src_dir):
            for n in names:
                full = os.path.join(dirpath, n)
                rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
                if rel in copied:
                    continue
                dst = os.path.join(tree, target(rel))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(full, dst)
                copied.append(rel)

    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dirpath, _, names in os.walk(tree):
            for n in names:
                full = os.path.join(dirpath, n)
                arc = os.path.join(NAME + "-" + ver, os.path.relpath(full, tree))
                z.write(full, arc.replace(os.sep, "/"))

    # The three assets beside the zip: the hash, the version and the bootstrap. install.ps1
    # resolves a release through these, so a tag that is missing one is not installable.
    import hashlib
    with open(zip_path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with open(zip_path + ".sha256", "w", encoding="ascii", newline="\n") as f:
        f.write("%s  %s\n" % (digest, os.path.basename(zip_path)))
    for extra in ("VERSION", "install.ps1"):
        shutil.copy2(os.path.join(ROOT, extra), os.path.join(out, extra))

    # No dnsroute.toml in the zip: config.py writes it into %APPDATA%\dnsroute the first time
    # it runs, from the same template. A copy here could only ever go stale.

    total = sum(os.path.getsize(os.path.join(tree, target(f))) for f in copied)
    print("version   %s" % ver)
    print("files     %d" % len(copied))
    print("unpacked  %.1f MB  %s" % (total / 1e6, tree))
    print("zip       %.1f MB  %s" % (os.path.getsize(zip_path) / 1e6, zip_path))


if __name__ == "__main__":
    build()
