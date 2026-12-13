"""ensure - keep-alive. Runs every minute as the logged-on user and repairs what stopped.

Order of checks:
  1. is the resolver service running?          -> start it
  2. does it actually answer a query?          -> if not, remove our rules so DNS falls
                                                  back to the ISP resolver instead of
                                                  black-holing blocked names
  3. do the rules match the domain file?       -> re-apply
  4. is the watcher heartbeat fresh?           -> restart the watcher task

Failing open is deliberate: a broken resolver must never make the machine worse than
having no bypass at all. Every action is appended to logs/ensure.log.
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dnsroute_lib as L

HEARTBEAT = os.path.join(L.STATE, "watcher.json")
STALE_SECONDS = 300
LOG = "ensure.log"
# the release check lives here because this task already runs every minute: one GET a day,
# its answer in a state file, and nothing installed without a person asking
UPDATE_STATE = os.path.join(L.STATE, "update.json")
UPDATE_EVERY = 24 * 3600


def run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        L.log(LOG, "run %s failed: %r" % (args[:2], e))
        return None


def service_running():
    p = run(["sc.exe", "query", "dnsroute"])
    return bool(p and "RUNNING" in p.stdout)


def resolver_answers():
    """A real query through the local resolver, not just a running process.

    udp_query returns [] on failure instead of raising, so the answer has to be checked.
    """
    for _ in range(3):
        try:
            if L.udp_query("127.0.0.1", "example.com", timeout=2.0):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def instant_on():
    return os.path.exists(os.path.join(L.STATE, "instant.json"))


def instant_servers():
    """What the adapter is pointed at right now."""
    import json as _json
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              "(Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object "
                              "{ $_.ServerAddresses -contains '127.0.0.1' }).InterfaceIndex -join ','"],
                             capture_output=True, text=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (out.stdout or "").strip()
    except Exception:
        return ""


def repair_instant():
    """instant.json says every name should go to the resolver; make that true again.

    DHCP renewal and adapter resets put the DNS server back without touching our state, so
    the file alone is not proof. Re-applying is cheap and idempotent.
    """
    if instant_servers():
        return False
    try:
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "instant.py"), "on"],
                           capture_output=True, text=True, timeout=90,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        L.log(LOG, "instant mode re-applied: %s" % (p.stdout or "").strip()[:120])
        return True
    except Exception as e:
        L.log(LOG, "could not re-apply instant mode: %r" % e)
        return False


def turn_instant_off():
    """Point the adapter at 1.1.1.1 before anything else: with instant mode on, a dead
    resolver breaks every lookup, not just the routed ones, and handing DNS back to the ISP
    would bring the block pages back while nobody is watching."""
    try:
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "instant.py"), "off"],
                           capture_output=True, text=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        L.log(LOG, "instant mode off (fail open): %s" % (p.stdout or "").strip()[:120])
        return True
    except Exception as e:
        L.log(LOG, "could not turn instant mode off: %r" % e)
        return False


def drop_rules(reason):
    rules = L.nrpt_rules()
    count = sum(len(g) for g in rules.values())
    for guids in rules.values():
        for guid in guids:
            L.nrpt_remove(guid)
    if count:
        L.flush_dns()
    L.log(LOG, "%s; removed %d rule(s) to fail open" % (reason, count))
    return count


HEARTBEAT = os.path.join(L.STATE, "ensure.json")


def beat(note=""):
    """Say that this ran, before doing anything.

    ensure.log only records changes, so a quiet hour and a dead task looked identical - the
    tray said "last check 105 minutes ago" when the check had run a minute ago and found
    nothing to do. A timestamp per run separates "nothing needed doing" from "not running",
    and the second one matters: this is the dead man's switch.
    """
    try:
        os.makedirs(L.STATE, exist_ok=True)
        with open(HEARTBEAT, "w", encoding="utf-8") as f:
            json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "note": note}, f)
    except OSError:
        pass


def update_due():
    """Is a release check owed? No new task and no new process: this one is already here."""
    if not L.is_on("update.check"):
        return False
    try:
        age = time.time() - os.path.getmtime(UPDATE_STATE)
    except OSError:
        return True
    return age > UPDATE_EVERY


def check_update(actions):
    if not update_due():
        return
    p = run([sys.executable, "-B",
             os.path.join(os.path.dirname(os.path.abspath(__file__)), "update.py"), "--check"])
    line = (p.stdout or "").strip() if p else ""
    # only a change is worth a log line: "up to date" once a day is noise, and this log
    # records changes, not runs
    if "available" in line:
        actions.append(line)


def main():
    actions = []
    beat()

    # paused means hands off: DNS was left at 1.1.1.1 by apply, the service is meant to be
    # stopped, and restarting it would undo the pause the user asked for
    if L.setting("route.dns").lower() == "cloudflare":
        return 0

    # background.keepalive off: this task is the dead man's switch, and somebody who turns it
    # off is asking for nothing to be repaired behind their back
    if not L.is_on("background.keepalive"):
        L.log("ensure.log", "background.keepalive is off; nothing checked")
        return 0

    if not service_running():
        run(["sc.exe", "start", "dnsroute"])
        time.sleep(3)
        actions.append("started resolver" if service_running() else "resolver would not start")

    if not resolver_answers():
        if instant_on():
            turn_instant_off()
        drop_rules("resolver not answering")
        print("resolver not answering; failed open")
        return 1

    # the adapter is reconciled in both scopes, and on every pass: at logon this task can
    # run before the adapter has an address, and a DHCP renewal puts the old resolver back
    repair_instant()

    # keep state/owner.json current: the tray reads it instead of probing every second
    try:
        import dnsowner
        dnsowner.publish()
    except Exception:
        pass

    added, removed = L.reconcile()
    if added or removed:
        actions.append("rules +%d -%d" % (added, removed))

    check_update(actions)

    try:
        age = time.time() - os.path.getmtime(HEARTBEAT)
    except OSError:
        age = None
    if age is None or age > STALE_SECONDS:
        # kill first: a watcher stuck in a loop ignores "schtasks /end"
        run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'watcher\\.py' } | "
             "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"])
        run(["schtasks.exe", "/run", "/tn", "dnsroute-watcher"])
        actions.append("restarted watcher (heartbeat %s)" %
                       ("missing" if age is None else "%d s old" % age))

    if actions:
        L.log(LOG, "; ".join(actions))
        print("; ".join(actions))
    return 0


if __name__ == "__main__":
    sys.exit(main())
