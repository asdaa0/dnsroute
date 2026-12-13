"""apply - turn the two settings into the real state. The only place that does.

    routing on  + privacy off  -> adapter points at the resolver, every name routed
    routing on  + privacy on   -> adapter normal, only the listed names routed
    routing off                -> adapter normal, no rules at all

Everything else (tray, bat, keep-alive) just flips a flag and calls this, so there is one
definition of what the settings mean.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dnsroute_lib as L

INSTANT_FILE = os.path.join(L.STATE, "instant.json")


def instant(action):
    exe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "instant.py")
    try:
        p = subprocess.run([sys.executable, exe, action], capture_output=True, text=True, timeout=90,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (p.stdout or "").strip()
    except Exception as e:
        return "instant %s failed: %r" % (action, e)


def drop_rules():
    """Every rule this project owns, gone. One call: see nrpt_remove_matching."""
    count = L.nrpt_remove_all()
    if count:
        L.flush_dns()
    return count


import dnsowner


def main():
    try:
        return _main()
    finally:
        # every path ends with a fresh answer about who owns DNS: the tray caches it, and a
        # pause changes the adapter without going through the route-all branch
        try:
            dnsowner.publish()
        except Exception:
            pass


def _main():
    # both answers come from dnsroute.toml, and a flag on the command line wins for one run
    paused = L.setting("route.dns").lower() == "cloudflare"
    listed_only = L.setting("route.scope").lower() == "listed"
    if not paused and not listed_only:
        # A pause left the adapter at the address dnsroute found. Asking "who owns DNS" while
        # that is still there answers "somebody typed it in", and route-all would fall back to
        # the listed names for no reason - so take it back first.
        out = instant("reclaim").strip()
        if out:
            print(out)

    state = dnsowner.classify()

    if paused:
        L.root_rule_remove()
        print(instant("off"))
        print("paused: removed %d rule(s), adapter restored" % drop_rules())
        return 0

    if listed_only:
        # privacy mode is defined by the name rules alone; a root rule would contradict it
        L.root_rule_remove()
        print(instant("off"))
        added, removed = L.reconcile()
        print("privacy mode: +%d -%d, %d name(s) routed, everything else goes to the ISP"
              % (added, removed, len(L.read_lines(L.BLOCKED))))
        return 0

    # Route-all: the root rule does the work, so the adapter only needs to be taken over when
    # nobody else is using it. That is what keeps dnsroute out of a VPN's way.
    owner = state["owner"]
    if owner in ("manual", "unknown"):
        L.root_rule_remove()
        print("%s: leaving DNS alone, routing the listed names only" % owner)
    else:
        if owner in ("dhcp", "fallback"):
            print(instant("on"))
        # instant.json records the original adapter state, so it is safe to call again
        if not L.root_rule_present() and not L.root_rule_add():
            print("could not add the root rule; falling back to the adapter setting")
            print(instant("on"))
        elif L.root_rule_present():
            print("root rule: every name goes to the resolver")

    added, removed = L.reconcile()
    print("applied: +%d -%d, %d name(s) listed" % (added, removed, len(L.read_lines(L.BLOCKED))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
