"""learn - read your browser history and add the blocked names in it to the list.

Reads your browser history (Chrome, Edge, Brave) plus learn-candidates.txt, resolves each
name against the ISP resolver, and promotes anything that comes back as a block page. The
point is the first visit: a site you open regularly is already routed before you click it,
so you never see the block page or the failed load.

Off by default - it reads local browser files, and that is not something to do behind
someone's back. Two ways to run it:

    dnsroute.bat learn          one pass now, whatever background.learn says
    python learn.py --force     the same, from a checkout

With background.learn = true the installer also registers a task that runs it every 15
minutes. Cost: a few hundred DNS queries per run, against your own ISP resolver.
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import dnsroute_lib as L

STATE_FILE = os.path.join(L.STATE, "learn.json")
SEEN_FILE = os.path.join(L.STATE, "seen-ips.json")
LEGACY_FLAG = os.path.join(L.STATE, "precheck.on")
MAX_CANDIDATES = 400
HISTORY_LIMIT = 1200

BROWSERS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "BraveSoftware", "Brave-Browser", "User Data"),
]


def enabled():
    """background.learn in dnsroute.toml: schedule it, or leave it to a person to run.

    Off by default. --force ignores it, because the command line is a person asking for
    one pass right now, which is not the same thing as asking for a timer."""
    return C.on("background.learn")



def history_domains():
    """Registrable domains from recent history. The database is copied first: the live
    file is locked while the browser runs."""
    found = []
    for profile_root in BROWSERS:
        if not os.path.isdir(profile_root):
            continue
        try:
            profiles = [d for d in os.listdir(profile_root) if d == "Default" or d.startswith("Profile ")]
        except OSError:
            continue
        for profile in profiles:
            src = os.path.join(profile_root, profile, "History")
            if not os.path.exists(src):
                continue
            tmp = None
            try:
                fd, tmp = tempfile.mkstemp(suffix=".sqlite")
                os.close(fd)
                shutil.copy2(src, tmp)
                con = sqlite3.connect(tmp)
                rows = con.execute(
                    "SELECT url FROM urls ORDER BY last_visit_time DESC LIMIT ?", (HISTORY_LIMIT,)
                ).fetchall()
                con.close()
                for (url,) in rows:
                    if not url:
                        continue
                    host = url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
                    if host and not L.skip_name(host):
                        found.append(host)
            except Exception:
                pass
            finally:
                if tmp and os.path.exists(tmp):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
    return found


def isp_server():
    for line in L.read_lines(os.path.join(L.STATE, "isp-dns.txt")):
        return line.split()[0]
    return "192.168.1.1"


def main(force=False):
    if not force and not enabled():
        return 0

    block_ips = set(L.block_ips())
    seen = set(L.load_json(SEEN_FILE, []))
    server = isp_server()

    names = []
    for raw in history_domains() + [c.lower() for c in L.read_lines(L.CANDIDATES)]:
        d = L.registrable(raw)
        if d and not L.skip_name(d) and d not in names:
            names.append(d)
    names = names[:MAX_CANDIDATES]

    promoted, checked = 0, 0
    for name in names:
        answers = L.udp_query(server, name)
        checked += 1
        if not answers:
            continue
        if any(ip in block_ips for ip in answers):
            if L.promote(name):
                promoted += 1
            continue
        # an unfamiliar address serving the wrong certificate is a block page too
        for ip in answers:
            if ip in seen:
                continue
            seen.add(ip)
            if L.tls_cert_matches(ip, name) is False:
                if ip not in block_ips:
                    with open(L.KNOWN_IPS, "a", encoding="utf-8") as f:
                        f.write("%s  # learned %s\n" % (ip, time.strftime("%Y-%m-%d")))
                    block_ips.add(ip)
                if L.promote(name):
                    promoted += 1
                break

    L.save_json(SEEN_FILE, sorted(seen)[-5000:])
    L.save_json(STATE_FILE, {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "checked": checked,
        "promoted": promoted,
        "candidates": len(names),
    })
    # a timer says nothing; a person who typed the command deserves one line back
    if force:
        print("checked %d name(s), promoted %d, %d candidate(s)" % (checked, promoted, len(names)))
    if promoted:
        L.log("learn.log", "checked %d, promoted %d" % (checked, promoted))
    return 0


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="one pass over the browser history")
    ap.add_argument("--force", action="store_true",
                    help="run even though background.learn is off (this is what dnsroute.bat learn does)")
    ap.add_argument("--status", action="store_true", help="print the setting and the last run, change nothing")
    args = ap.parse_args()

    if args.status:
        last = {}
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                last = json.load(f)
        except (OSError, ValueError):
            pass
        print(json.dumps({"scheduled": enabled(), "last_run": last}, indent=2))
        sys.exit(0)

    sys.exit(main(force=args.force))
