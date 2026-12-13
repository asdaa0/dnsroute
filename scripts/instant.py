"""instant - point the network adapter at the local resolver so nothing is ever blocked.

Without this, Windows asks the ISP resolver first, gets the block page, and the watcher
promotes the name a few seconds later: the first visit fails and the page needs a reload.
With this, the ISP resolver is never asked, so a blocked name resolves correctly the first
time. The local resolver caches, so repeat lookups cost about 0.3 ms.

  python scripts/instant.py on|off|status

Needs admin. The original adapter setting is saved first, so `off` (and the keep-alive's
fail-open path) can put it back exactly.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dnsroute_lib as L

STATE_FILE = os.path.join(L.STATE, "instant.json")
RESOLVER = "127.0.0.1"
SAFE = ["1.1.1.1", "1.0.0.1"]   # where DNS lands when this stops running


def ps(command, timeout=60):
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                       capture_output=True, text=True, timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return (p.stdout or "").strip(), (p.stderr or "").strip()


ADAPTER_PS = (
    "Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and "
    "$_.NetAdapter.Status -eq 'Up' -and $_.InterfaceAlias -notmatch "
    "'Tailscale|Wintun|WireSock|VPN|TAP|Loopback' } | "
    "Select-Object -First 1 | ForEach-Object { '{0}|{1}' -f $_.InterfaceIndex, $_.InterfaceAlias }"
)


def adapter():
    out, _ = ps(ADAPTER_PS)
    for line in out.splitlines():
        if "|" in line:
            idx, alias = line.split("|", 1)
            return int(idx.strip()), alias.strip()
    return None, None


def is_private(server):
    """A LAN address is the router or the ISP box; anything public was chosen by hand."""
    return (server.startswith("192.168.") or server.startswith("10.")
            or server.startswith("127.") or server.startswith("172.16.") or server.startswith("172.17.")
            or server.startswith("172.18.") or server.startswith("172.19.") or server.startswith("172.2")
            or server.startswith("172.30.") or server.startswith("172.31.") or server.startswith("169.254."))


def externally_set(servers):
    """True when the adapter points at a resolver this project did not choose.

    1.1.1.1 does not count: that is where this project parks DNS when it pauses, so it has
    to be able to take the adapter back from it.
    """
    return bool(servers) and not all(is_private(s) or s in SAFE for s in servers)


def current_servers(idx):
    out, _ = ps("(Get-DnsClientServerAddress -InterfaceIndex %d -AddressFamily IPv4)."
                "ServerAddresses -join ','" % idx)
    return [s.strip() for s in out.split(",") if s.strip()]


def set_servers(idx, servers):
    if servers:
        ps("Set-DnsClientServerAddress -InterfaceIndex %d -ServerAddresses %s -ErrorAction Stop"
           % (idx, ",".join("'%s'" % s for s in servers)))
    else:
        ps("Set-DnsClientServerAddress -InterfaceIndex %d -ResetServerAddresses -ErrorAction Stop" % idx)


def status():
    saved = L.load_json(STATE_FILE, {})
    idx, alias = adapter()
    servers = current_servers(idx) if idx else []
    on = bool(saved) and servers == [RESOLVER]
    return {"on": on, "adapter": alias, "servers": servers, "saved": saved,
            "safe": bool(saved.get("safe"))}


def adopt():
    """Take the adapter over because somebody said yes, recording what was there first.

    turn_on() refuses when the value was typed into Windows, which is right for a background
    repair but wrong here: the installer has just asked, and the answer was yes. The original
    is written to instant.json, so pausing and uninstalling can both put it back.
    """
    idx, alias = adapter()
    if idx is None:
        print("no adapter to change")
        return 1
    servers = current_servers(idx)
    if servers == [RESOLVER]:
        print("already %s" % RESOLVER)
        return 0
    L.save_json(STATE_FILE, {"ifindex": idx, "alias": alias, "servers": servers,
                             "safe": safe_to_restore(servers)})
    set_servers(idx, [RESOLVER])
    L.flush_dns()
    after = current_servers(idx)
    L.log("instant.log", "adopt on %s: %s -> %s" % (alias, servers, after))
    print("adopted %s: %s -> %s" % (alias, servers, after))
    return 0 if after == [RESOLVER] else 1


def reclaim():
    """Take the adapter back when it is sitting at the address dnsroute found.

    A pause puts the original back, so after one the adapter holds a value that looks typed
    in by a person. If it is exactly the value in instant.json then it is ours to take, and
    leaving it alone would quietly drop route-all down to the listed names.
    """
    idx, alias = adapter()
    saved = L.load_json(STATE_FILE, {}).get("servers") or []
    if idx is None or not saved:
        return 0
    if current_servers(idx) != saved:
        return 0
    return turn_on()


def turn_on():
    idx, alias = adapter()
    if idx is None:
        print("no physical adapter found")
        return 1
    servers = current_servers(idx)
    if servers == [RESOLVER]:
        print("instant already on (%s)" % alias)
        return 0
    # Pause puts the original back, so after a pause the adapter sits at a value that looks
    # hand-set. Taking it over again is not overriding a person's choice - it is the same
    # choice being made a second time - so that one value is exempt from the guard.
    saved = L.load_json(STATE_FILE, {}).get("servers") or []
    if externally_set(servers) and not (saved and servers == saved):
        # The user set DNS in Windows (1.1.1.1 with a DoH template, say). Overwriting it
        # would silently undo that, and it already does what this project would do.
        L.log("instant.log", "left alone on %s: DNS is set in Windows (%s)" % (alias, servers))
        print("left alone: DNS on %s is set outside this project (%s)" % (alias, ",".join(servers)))
        return 0
    L.save_json(STATE_FILE, {"ifindex": idx, "alias": alias, "servers": servers,
                             "safe": safe_to_restore(servers)})
    set_servers(idx, [RESOLVER])
    L.flush_dns()
    after = current_servers(idx)
    ok = after == [RESOLVER]
    L.log("instant.log", "%s on %s: %s -> %s (%s)" %
          ("on" if ok else "FAILED", alias, servers, after, "ok" if ok else "check permissions"))
    print("instant on (%s): %s -> %s" % (alias, servers, after))
    return 0 if ok else 1


def unsafe_resolvers(probe_gateway=True):
    """The addresses that answer with the block page: the ISP's resolver, and the block IPs.

    Both are recorded rather than guessed: state\\isp-dns.txt is what the installer saw, the
    block-page addresses are the ones the watcher matches, and the default gateway is asked
    for because a laptop on another network has a different one.
    """
    bad = set()
    for line in L.read_lines(os.path.join(L.STATE, "isp-dns.txt")):
        if line.strip():
            bad.add(line.strip())
    try:
        bad.update(L.block_ips())
    except Exception:
        pass
    if probe_gateway:
        try:
            gw, _ = ps("(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | "
                       "Select-Object -First 1).IPv4DefaultGateway.NextHop")
            if gw.strip():
                bad.add(gw.strip())
        except Exception:
            pass
    return bad


def safe_to_restore(servers, probe_gateway=True):
    """Whether handing the adapter back to these addresses would put the blocks back.

    No record means DHCP, and DHCP here means the router, which is the ISP's resolver - so
    that is not safe either. Only an address somebody chose that is not the filtering one
    counts.
    """
    if not servers:
        return False
    bad = unsafe_resolvers(probe_gateway)
    return not any(s in bad for s in servers)


def turn_off():
    """Pause: put the adapter back the way dnsroute found it, unless that was the ISP.

    Two answers, in order. If the address that was there before is known and is not the
    filtering resolver, that is what comes back - pausing then leaves the machine exactly as
    it was found, which is what "off" should mean. If it is unknown, or it is the router
    (DHCP, or typed in as the gateway), DNS lands on 1.1.1.1 instead: handing it back to the
    filtering resolver would put every block straight back, which is not what pausing is for.
    """
    idx, alias = adapter()
    if idx is None:
        print("no adapter to change")
        return 1
    if externally_set(current_servers(idx)):
        print("left alone: DNS on %s is set outside this project" % alias)
        return 0

    saved = L.load_json(STATE_FILE, {}).get("servers") or []
    if safe_to_restore(saved):
        set_servers(idx, saved)
        L.flush_dns()
        L.log("instant.log", "off on %s: back to %s (as found)" % (alias, ",".join(saved)))
        print("instant off: %s, as it was before dnsroute" % ",".join(saved))
        return 0

    set_servers(idx, SAFE)
    L.flush_dns()
    L.log("instant.log", "off on %s: %s (no safe original: %s)" % (alias, ",".join(SAFE), saved or "DHCP"))
    print("instant off: %s" % ",".join(SAFE))
    return 0


def restore():
    """Put the adapter back to exactly what Windows had. Used by uninstall, not by pause."""
    saved = L.load_json(STATE_FILE, {})
    idx = saved.get("ifindex") or adapter()[0]
    if idx is None:
        print("no adapter to restore")
        return 1
    servers = saved.get("servers") or []
    set_servers(idx, servers)
    L.flush_dns()
    L.log("instant.log", "restore on %s: %s" % (saved.get("alias", idx), servers or "DHCP"))
    print("restored %s" % (servers or "DHCP"))
    try:
        os.unlink(STATE_FILE)
    except OSError:
        pass
    return 0


def main(argv):
    action = (argv[0] if argv else "status").lower()
    if action == "adopt":
        return adopt()
    if action == "reclaim":
        return reclaim()
    if action == "on":
        return turn_on()
    if action == "off":
        return turn_off()
    if action == "restore":
        return restore()
    print(json.dumps(status(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
