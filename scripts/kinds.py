"""Why is a domain blocked? Records the answer for every name the watcher promotes.

Three kinds, and they need different fixes:

  dns   the ISP answers with the block page - the name is filtered, the address is not.
        Our resolver fixes it; nothing else is needed.
  sni   the address is right and the TCP handshake completes, but the TLS handshake is
        reset once the hostname appears. A resolver cannot fix this.
  ip    the address itself is filtered, so the connection never opens. A resolver cannot
        fix this either.

The third column is what the tray counts, and logs\blocked-kinds.txt is the record.
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dnsroute_lib as L
import nettest

KINDS = L.KINDS

LABEL = {"DNS_BLOCKED": "dns", "SNI_BLOCKED": "sni", "IP_BLOCKED": "ip", "OK": "ok"}


def isp_server():
    """The resolver of the network we are on now, not the one seen at install time.

    On a phone hotspot or any new network the stored address points at nothing, and the
    classification then says unknown - which reads like a fact about the site instead of a
    fact about the network. The gateway always answers, so it wins.
    """
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | "
             "Select-Object -First 1).IPv4DefaultGateway.NextHop"],
            capture_output=True, text=True, timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        gw = (out.stdout or "").strip()
        if gw and gw.count(".") == 3:
            return gw
    except Exception:
        pass
    for line in L.read_lines(os.path.join(L.STATE, "isp-dns.txt")):
        line = line.strip()
        if line:
            return line
    return None


def classify(host):
    """Returns one of dns / sni / ip / ok / unknown, and never raises."""
    try:
        rec = nettest.check(host, nettest.load_block_ips(), isp_server=isp_server())
        return LABEL.get(rec.get("verdict", ""), "unknown"), rec
    except Exception:
        return "unknown", {}


def record(host):
    kind, rec = classify(host)
    if kind == "unknown":
        # no answer from this network says nothing about the domain, so do not write it down
        return kind
    line = "%s  %-7s %s  %s" % (host, kind, time.strftime("%Y-%m-%d %H:%M"),
                                (rec.get("detail") or "")[:70])
    os.makedirs(L.STATE, exist_ok=True)
    with open(KINDS, "a", encoding="utf-8") as f:
        f.write(line.rstrip() + "\n")
    return kind


def summary():
    counts = {}
    for line in L.read_lines(KINDS):
        parts = line.split()
        if len(parts) >= 2:
            counts[parts[1]] = counts.get(parts[1], 0) + 1
    return counts


if __name__ == "__main__":
    if len(sys.argv) > 1:
        for host in sys.argv[1:]:
            print(record(host))
    else:
        for kind, n in sorted(summary().items()):
            print("%-8s %d" % (kind, n))
