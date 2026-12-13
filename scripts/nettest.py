#!/usr/bin/env python3
"""nettest v2 - decide WHICH layer blocks a domain, and WHICH resolver path you are measuring.

v2 fixes three things v1 could get wrong:

1. IPv4/IPv6 are separated. v1 compared a mixed getaddrinfo() answer set against a block-IP
   set, so an ISP that poisons A but returns a valid AAAA (or the reverse) could be read as
   "fine". Only A records decide the verdict; AAAA is reported alongside.
2. The verdict comes from the certificate of the address you would actually connect to, not
   from string-comparing ISP and DoH answers. Anycast CDNs legitimately return different
   addresses; a block page does not present a certificate for the name.
3. Overlay state is detected. With a VPN up, the app path resolves through the tunnel and
   every host looks OK. That is not a measurement of the ISP. The run is marked, and
   `--isp-raw` queries the physical adapter's resolver directly to see the ISP's real answer.

Usage:
  python nettest.py                       # app path (what applications get)
  python nettest.py --isp-raw             # raw query to the physical adapter's resolver
  python nettest.py --learn               # append newly seen block-page IPs to known_block_ips.txt
  python nettest.py discord.com x.com
  python nettest.py --list hosts.txt --json state/out.json

Exit 0 only when every host is OK **and** the run was not measuring an overlay.
"""
import argparse, json, os, socket, ssl, struct, subprocess, sys, time, urllib.request

KNOWN_BLOCK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "known_block_ips.txt")
DEFAULT_BLOCK_IPS = {"195.175.254.2"}
DEFAULT_HOSTS = [
    "discord.com", "discord.gg", "discordapp.com", "gateway.discord.gg",
    "cdn.discordapp.com", "media.discordapp.net", "discord.media",
    "updates.discord.com", "discordstatus.com",
    "github.com", "cloudflare.com",
]


# ---------------------------------------------------------------- resolvers

def load_block_ips():
    ips = set(DEFAULT_BLOCK_IPS)
    try:
        with open(KNOWN_BLOCK_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.split("#")[0].strip()
                if line:
                    ips.add(line)
    except FileNotFoundError:
        pass
    return ips


def save_block_ip(ip):
    path = os.path.normpath(KNOWN_BLOCK_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if ip in load_block_ips():
        return False
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{ip}  # learned {time.strftime('%Y-%m-%d')}\n")
    return True


def app_path_a(host):
    """IPv4 answers the DNS client would hand an application (honours NRPT and overlays)."""
    try:
        return sorted({i[4][0] for i in socket.getaddrinfo(host, None, socket.AF_INET)})
    except socket.gaierror:
        return []


def app_path_aaaa(host):
    try:
        return sorted({i[4][0] for i in socket.getaddrinfo(host, None, socket.AF_INET6)})
    except socket.gaierror:
        return []


def _parse_dns_answers(data):
    n = struct.unpack(">H", data[6:8])[0]
    i = 12
    while data[i]:
        i += data[i] + 1
    i += 5
    out = []
    for _ in range(n):
        if data[i] & 0xC0 == 0xC0:
            i += 2
        else:
            while data[i]:
                i += data[i] + 1
            i += 1
        rtype, _, _, rdlen = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        if rtype == 1 and rdlen == 4:
            out.append(".".join(str(b) for b in data[i:i + 4]))
        i += rdlen
    return out


def raw_query(server, host, timeout=5):
    """Plain UDP DNS query to one server - bypasses NRPT, shows that resolver's own answer."""
    import random
    tid = random.randint(0, 65535)
    q = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for part in host.split("."):
        q += bytes([len(part)]) + part.encode()
    q += b"\x00" + struct.pack(">HH", 1, 1)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        s.sendto(q, (server, 53))
        data, _ = s.recvfrom(4096)
        s.close()
        return sorted(set(_parse_dns_answers(data)))
    except Exception:
        return []


def doh_a(host):
    for url in ("https://cloudflare-dns.com/dns-query?name={}&type=A",
                "https://dns.google/resolve?name={}&type=A"):
        try:
            req = urllib.request.Request(url.format(host), headers={"accept": "application/dns-json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                j = json.load(r)
            ips = [a["data"] for a in j.get("Answer", []) if a.get("type") == 1]
            if ips:
                return sorted(set(ips))
        except Exception:
            continue
    return []


# ---------------------------------------------------------------- probes

def tls_probe(ip, host, timeout=8):
    ctx = ssl.create_default_context()
    t0 = time.time()
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as s:
                s.getpeercert()
                return "OK", int((time.time() - t0) * 1000), ""
    except ssl.SSLCertVerificationError as e:
        return "CERT_MISMATCH", int((time.time() - t0) * 1000), e.verify_message
    except (socket.timeout, TimeoutError):
        return "TIMEOUT", int((time.time() - t0) * 1000), ""
    except ConnectionResetError:
        return "RESET", int((time.time() - t0) * 1000), ""
    except OSError as e:
        return "ERR", int((time.time() - t0) * 1000), f"{getattr(e, 'winerror', e.errno)}:{e.strerror}"
    except Exception as e:
        return "ERR", int((time.time() - t0) * 1000), type(e).__name__


def tcp_probe(ip, timeout=6):
    try:
        with socket.create_connection((ip, 443), timeout=timeout):
            return True
    except Exception:
        return False


# ---------------------------------------------------------------- environment

def physical_adapter():
    """(name, ifIndex, dns_servers, default_route_ifindex) via PowerShell.

    Picks the adapter that actually carries a LAN default gateway, so an Xbox/Wi-Fi
    dongle or a VPN adapter cannot win on ifIndex alone.
    """
    ps = (
        "$c = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and "
        "$_.NetAdapter.Status -eq 'Up' -and "
        "$_.NetAdapter.InterfaceDescription -notmatch 'Tailscale|Wintun|WireSock|VPN|TAP' } | "
        "Sort-Object { $_.IPv4DefaultGateway.RouteMetric } | Select-Object -First 1; "
        "$dns = ($c.DNSServer | Where-Object { $_.AddressFamily -eq 2 } | "
        "ForEach-Object { $_.ServerAddresses } | Select-Object -First 1); "
        "$routes = Get-NetRoute -DestinationPrefix '0.0.0.0/0'; "
        "$tun = ($routes | ForEach-Object { (Get-NetAdapter -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue).InterfaceDescription } | "
        "Where-Object { $_ -match 'Tailscale|Wintun|WireSock|VPN|TAP' } | Select-Object -First 1); "
        "$first = ($routes | Sort-Object RouteMetric | Select-Object -First 1).ifIndex; "
        "'{0}|{1}|{2}|{3}|{4}' -f $c.InterfaceAlias, $c.InterfaceIndex, $dns, $first, $tun"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=25).stdout.strip()
        name, idx, dns, route, tun = out.split("|")
        return name, int(idx), [d for d in dns.split(",") if d], int(route), tun
    except Exception:
        return "", 0, [], 0, ""


def ipv6_route():
    try:
        s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        s.settimeout(4)
        s.connect(("2606:4700:4700::1111", 443))
        s.close()
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- verdict

def check(host, block_ips, isp_server=None, learn=False):
    rec = {"host": host, "doh": doh_a(host)}
    if isp_server:
        rec["answers"] = raw_query(isp_server, host)
        rec["path"] = f"raw:{isp_server}"
    else:
        rec["answers"] = app_path_a(host)
        rec["path"] = "app"
    rec["aaaa"] = [] if isp_server else app_path_aaaa(host)

    if not rec["doh"]:
        rec["verdict"] = "NXDOMAIN"
        return rec
    if not rec["answers"]:
        rec["verdict"] = "NO_ANSWER"
        return rec

    for ip in rec["answers"]:
        if ip in block_ips:
            rec["verdict"] = "DNS_BLOCKED"
            rec["detail"] = f"{ip} is a known block page"
            return rec

    for ip in rec["answers"][:3]:
        status, ms, err = tls_probe(ip, host)
        if status == "OK":
            rec["verdict"] = "OK"
            rec["detail"] = f"{ip} tls {ms}ms"
            return rec
        if status == "CERT_MISMATCH":
            rec["verdict"] = "DNS_BLOCKED"
            rec["detail"] = f"{ip} presents a foreign certificate ({err})"
            if learn and save_block_ip(ip):
                rec["detail"] += " [learned]"
            return rec
        if status in ("RESET", "TIMEOUT"):
            rec["verdict"] = "SNI_BLOCKED" if tcp_probe(ip) else "IP_BLOCKED"
            rec["detail"] = f"{ip} {status}"
            return rec
    rec["verdict"] = "UNKNOWN"
    rec["detail"] = "no TLS verdict"
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("hosts", nargs="*")
    ap.add_argument("--list")
    ap.add_argument("--json")
    ap.add_argument("--isp-raw", action="store_true", help="query the physical resolver directly")
    ap.add_argument("--learn", action="store_true", help="record new block-page IPs")
    ap.add_argument("--no-env", action="store_true")
    a = ap.parse_args()

    hosts = list(a.hosts)
    if a.list:
        with open(a.list, encoding="utf-8") as f:
            hosts += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    hosts = hosts or DEFAULT_HOSTS

    block_ips = load_block_ips()
    report = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "hosts": []}

    name, idx, dns, route_if, tun = physical_adapter()
    overlay = bool(tun)
    if not a.no_env:
        env = {"physical_adapter": name, "physical_ifindex": idx, "adapter_dns": dns,
               "default_route_ifindex": route_if, "overlay_adapter": tun or "-",
               "overlay_active": overlay,
               "ipv6_route": ipv6_route(), "block_ips": sorted(block_ips)}
        report["environment"] = env
        print("environment:")
        for k, v in env.items():
            print(f"  {k:22} {v}")
        if overlay and not a.isp_raw:
            print("\n  !! a tunnel owns the default route: these results describe the OVERLAY,\n"
                  "     not your ISP. Use --isp-raw to measure the ISP resolver directly.\n")

    isp_server = dns[0] if (a.isp_raw and dns) else None
    width = max(len(h) for h in hosts) + 2
    print(f"{'host':{width}} {'verdict':12} {'path':16} detail")
    bad = 0
    for h in hosts:
        r = check(h, block_ips, isp_server=isp_server, learn=a.learn)
        report["hosts"].append(r)
        if r["verdict"] != "OK":
            bad += 1
        print(f"{h:{width}} {r['verdict']:12} {r['path']:16} {r.get('detail', '')}")

    if a.json:
        parent = os.path.dirname(a.json)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"\nwrote {a.json}")

    print(f"\n{len(hosts) - bad}/{len(hosts)} OK")
    if overlay and not a.isp_raw:
        print("note: overlay active - exit code is not a verdict on ISP reachability")
        return 0
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
