"""Who owns DNS on this machine right now, and what that costs the user.

Windows keeps two different answers for every adapter: the addresses actually in use, and
the ones a person typed in. The registry's NameServer value is present only when DNS was
set by hand, so "did a human do this?" is a read rather than a guess - and the same read
works on a Turkish Windows, unlike the localised text netsh prints.

The tray, the installer and apply.py all take their answer from here, so they can no longer
tell the user different things about the same machine.

    python scripts/dnsowner.py           JSON, for the other scripts
    python scripts/dnsowner.py --owner   the owner word alone, for dnsroute.bat
    python scripts/dnsowner.py --human   sentences, for a person

`--owner` exists because cmd cannot carry a python one-liner: `for /f` delimits its command
with single quotes, so `-c "import sys;sys.path.insert(0,r'%BIN%scripts')"` ends the command early
and the batch dies with "import was unexpected at this time". A verb on the script is one
quoted path and nothing to parse.
"""

import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dnsroute_lib as L

OURS = "127.0.0.1"
SAFE = {"1.1.1.1", "1.0.0.1"}          # where a pause and a fail-open park DNS
TUNNEL = re.compile(r"vpn|wintun|wireguard|wiresock|mullvad|tailscale|tap|proton|zerotier", re.I)
VPN_PROCESSES = ("mullvad", "wiresock", "wireguard", "protonvpn", "openvpn", "tailscale")

# Resolvers that only ever appear because a VPN put them there. A plain public resolver is
# not in this table: 9.9.9.9 means a person typed it, and saying "Quad9 set this" would be a
# guess dressed up as a fact.
VPN_DNS = {
    "10.64.0.1": "Mullvad",
    "10.2.0.1": "Proton VPN",
    "127.0.2.2": "Cloudflare WARP",
    "127.0.2.3": "Cloudflare WARP",
    "103.86.96.100": "NordVPN",
    "100.100.100.100": "Tailscale",
    "10.8.0.1": "a VPN",
}

# Resolvers a person would type in themselves. Seeing one of these means a human did it, even
# with a VPN connected, because no VPN pushes Quad9.
PUBLIC_DNS = {
    "1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9", "149.112.112.112",
    "208.67.222.222", "208.67.220.220", "94.140.14.14", "94.140.15.15",
    "45.90.28.0", "45.90.30.0", "64.6.64.6", "64.6.65.6", "77.88.8.8", "185.228.168.9",
}

# One PowerShell pass, one JSON object: three separate calls would triple the latency of a
# tray menu that has to stay instant.
_PROBE = r"""
# .NET's NetworkInterface answers in milliseconds what the Net* cmdlets take seconds to
# report (measured: 2.3s against 0.05s), and the tray asks on every menu open. The registry
# is read through .NET for the same reason: NameServer is present only when DNS was typed
# in, and unlike netsh's output it is not localised.
$adapters = @()
foreach ($ni in [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
    if ($ni.NetworkInterfaceType -eq 'Loopback') { continue }
    $props = $ni.GetIPProperties()
    $v4 = @($props.DnsAddresses | Where-Object { $_.AddressFamily -eq 'InterNetwork' } | ForEach-Object { $_.IPAddressToString })
    $v6 = @($props.DnsAddresses | Where-Object { $_.AddressFamily -eq 'InterNetworkV6' } | ForEach-Object { $_.IPAddressToString })
    $gw = @($props.GatewayAddresses | ForEach-Object { $_.Address.ToString() } | Where-Object { $_ -and $_ -ne '0.0.0.0' })
    $ns = ""; $dh = ""
    try {
        $k = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\' + $ni.Id)
        if ($k) { $ns = [string]$k.GetValue('NameServer'); $dh = [string]$k.GetValue('DhcpNameServer') }
    } catch { }
    $idx = 0
    try { $idx = $ni.GetIPProperties().GetIPv4Properties().Index } catch { }
    $adapters += [pscustomobject]@{
        alias   = [string]$ni.Name
        desc    = [string]$ni.Description
        status  = [string]$ni.OperationalStatus
        ifindex = [int]$idx
        guid    = [string]$ni.Id
        gateway = ($gw.Count -gt 0)
        ipv4    = @($v4)
        ipv6    = @($v6)
        static4 = @($ns -split '[, ]+' | Where-Object { $_ })
        dhcp4   = @($dh -split '[, ]+' | Where-Object { $_ })
    }
}
$rules = @()
foreach ($r in Get-DnsClientNrptRule) {
    $rules += [pscustomobject]@{ ns = (@($r.Namespace) -join ','); comment = [string]$r.Comment }
}
$procs = @(Get-Process -Name mullvad,wiresock,wireguard,protonvpn,openvpn,tailscale -ErrorAction SilentlyContinue |
           ForEach-Object { $_.ProcessName })
[pscustomobject]@{ adapters = $adapters; rules = $rules; processes = $procs } | ConvertTo-Json -Depth 6 -Compress
"""


def _list(value):
    """PowerShell hands back a scalar for a one-item array; callers want a list."""
    if value is None:
        return []
    if isinstance(value, list):
        return [v for v in value if v]
    return [value] if value else []


def probe():
    out = L.run_ps(_PROBE, timeout=60)
    start = out.find("{")
    if start < 0:
        return {"adapters": [], "rules": [], "processes": []}
    data = json.loads(out[start:])
    data["adapters"] = _list(data.get("adapters"))
    data["rules"] = _list(data.get("rules"))
    data["processes"] = _list(data.get("processes"))
    for a in data["adapters"]:
        a["ipv4"] = _list(a.get("ipv4"))
        a["ipv6"] = _list(a.get("ipv6"))
        a["static4"] = _list(a.get("static4"))
        a["dhcp4"] = _list(a.get("dhcp4"))
    return data


def _tunnels(data):
    """Tunnel adapters that are up, plus VPN programs running. Tailscale is reported like any
    other tunnel and left to the caller to weigh: it carries MagicDNS, not the whole machine."""
    found = []
    for a in data["adapters"]:
        if a.get("status") != "Up":
            continue
        if TUNNEL.search((a.get("alias") or "") + " " + (a.get("desc") or "")):
            found.append(a.get("alias") or a.get("desc"))
    for p in data["processes"]:
        if p not in found:
            found.append(p)
    return found


def classify(data=None):
    data = data or probe()
    adapters = data["adapters"]
    physical = [a for a in adapters
                if a.get("gateway") and not TUNNEL.search((a.get("alias") or "") + " " + (a.get("desc") or ""))]
    physical.sort(key=lambda a: 0 if a.get("status") == "Up" else 1)
    me = physical[0] if physical else None

    rules = data["rules"]
    ours = [r for r in rules if r.get("comment") == L.RULE_COMMENT]
    others = [r for r in rules if r.get("comment") != L.RULE_COMMENT]
    root_rule = any((r.get("ns") or "").strip() == "." for r in ours)

    addresses = list(me["ipv4"]) if me else []
    static = list(me["static4"]) if me else []
    tunnels = _tunnels(data)

    # what the adapter is actually using decides the owner; whether it was typed in decides
    # whether we are allowed to change it
    if OURS in addresses:
        owner = "ours"
    elif addresses and set(addresses) <= SAFE:
        owner = "fallback"
    elif static and not (set(static) <= SAFE) and OURS not in static:
        owner = "manual"
    elif addresses:
        owner = "dhcp"
    else:
        owner = "unknown"

    # Who wrote the value: Windows' own dialog, or a program that is running now. Only claimed
    # when the evidence is there - a VPN's own resolver, or a tunnel that is up.
    source, source_where = None, None
    if owner == "manual":
        named = next((VPN_DNS[a] for a in static if a in VPN_DNS), None)
        known_public = any(a in PUBLIC_DNS for a in static)
        running = [t for t in tunnels if named and named.split()[0].lower() in t.lower()]
        if named and running:
            source = named
            source_where = "set by %s, which is running" % named
        elif named:
            source = named
            source_where = "left behind by %s, which is not running now" % named
        elif tunnels and not known_public:
            source = tunnels[0]
            source_where = "set by %s, which is connected" % tunnels[0]
        else:
            source = "windows"
            source_where = ("typed into Windows' own network settings - nothing else that sets "
                            "DNS is running")

    return {
        "owner": owner,
        "source": source,
        "source_where": source_where,
        "adapter": (me or {}).get("alias"),
        "ifindex": (me or {}).get("ifindex"),
        "addresses": addresses,
        "static": static,
        "dhcp": list((me or {}).get("dhcp4") or []),
        "ipv6": (me or {}).get("ipv6") or [],
        "tunnels": tunnels,
        "vpn": next((t for t in tunnels if "tailscale" not in t.lower()), None),
        "root_rule": root_rule,
        "rules": len(ours),
        "other_rules": len(others),
        "can_take_over": owner in ("manual", "dhcp", "fallback"),
    }


def explain(state):
    """The two sentences a person needs: who has DNS, and what that costs them."""
    owner, addrs = state["owner"], ", ".join(state["addresses"]) or "nothing"
    if owner == "ours":
        return ["Windows is using dnsroute for every lookup."]
    if owner == "fallback":
        return ["DNS is parked on the fallback resolver (%s) because routing is paused." % addrs,
                "Blocked sites will not resolve while it stays paused."]
    if owner == "manual":
        lines = ["DNS on %s is %s, %s." % (state["adapter"], ", ".join(state["static"]),
                                          state["source_where"] or "set outside dnsroute")]
        if state["source"] == "windows":
            lines.append("To change it yourself: Settings > Network & Internet > %s > "
                         "DNS server assignment." % state["adapter"])
        elif state["source"]:
            lines.append("Disconnecting %s, or turning off its DNS option, hands DNS back."
                         % state["source"])
        lines += ["While that stays, dnsroute only routes the domains in your list - every other",
                  "lookup goes to that resolver, so a blocked site you have never opened can",
                  "still show the block page once."]
        return lines
    if owner == "dhcp":
        return ["DNS comes from your network (%s)." % addrs,
                "dnsroute can take it over, which is how every name - not just the ones in the",
                "list - goes through the encrypted resolver."]
    if owner == "unknown":
        return ["No adapter with a default route was found, so DNS is unknown."]
    return ["DNS owner not recognised."]


OWNER_FILE = os.path.join(L.STATE, "owner.json")


def publish(state=None):
    """Write the answer to state/owner.json so the tray can read it for free.

    The probe costs about a second (PowerShell start-up), and the tray asks every second; a
    file it can read in a millisecond is the difference between a menu and a busy core.
    """
    state = state or classify()
    try:
        os.makedirs(L.STATE, exist_ok=True)
        with open(OWNER_FILE, "w", encoding="utf-8") as f:
            json.dump(dict(state, ts=time.strftime("%Y-%m-%dT%H:%M:%S")), f)
    except OSError:
        pass
    return state


def main(argv):
    state = classify()
    publish(state)
    if "--owner" in argv:
        # one word, no JSON: dnsroute.bat :start compares it with "manual"
        print(state["owner"])
        return 0
    if "--human" in argv:
        print("%s on %s" % (state["owner"], state["adapter"]))
        for line in explain(state):
            print("  " + line)
        if state["tunnels"]:
            print("  tunnels up: %s" % ", ".join(state["tunnels"]))
        return 0
    print(json.dumps(state))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
