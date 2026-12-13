"""speedtest - what the bypass costs, per domain.

For each name it measures two paths:

  direct  - the ISP resolver, then a TLS connection to that address
  bypass  - this project's resolver (DoH to Cloudflare), then a TLS connection

A name only ever uses one path: everything in blocked-domains.txt goes through the bypass,
everything else goes direct. The point of the measurement is to show the price of that
split, and to catch a case where the bypass is slower than the thing it replaces.

  python scripts/speedtest.py                # default list
  python scripts/speedtest.py discord.com    # specific names
  python scripts/speedtest.py --json         # machine readable
"""
import json
import os
import socket
import ssl
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dnsroute_lib as L

STATE_FILE = os.path.join(L.STATE, "speedtest.json")
DEFAULT = ["discord.com", "github.com", "cloudflare.com", "wikipedia.org",
           "youtube.com", "instagram.com", "x.com", "google.com",
           "reddit.com", "stackoverflow.com", "netflix.com", "twitch.tv",
           "amazon.com", "spotify.com", "medium.com", "roblox.com",
           "4chan.org", "pastebin.com"]

# The resolver is the only tunable knob in this design: no packet-level tool, so there are
# no flags to trade off. These are the encrypted resolvers worth comparing.
PROVIDERS = {
    "cloudflare": "https://cloudflare-dns.com/dns-query",
    "google": "https://dns.google/dns-query",
    "quad9": "https://dns.quad9.net/dns-query",
    "adguard": "https://dns.adguard-dns.com/dns-query",
}


def progress(index, total, label, started, result):
    """One line per name, as it finishes: where it is, how long it took, what is left.

    The measurement is four paths per name with real timeouts, so a run takes a minute or
    two. Printing nothing for that long looks like a hang, and the log is what gets read
    afterwards - both want a line per name rather than a table that appears at the end.
    """
    elapsed = time.time() - started
    done = max(index, 1)
    left = (elapsed / done) * (total - index)
    if result is None:
        detail = "failed"
    else:
        total_ms = (result.get("via_app") or {}).get("total")
        detail = ("via app %d ms" % total_ms) if total_ms else "no answer"
    print("[%2d/%d] %-24s %-18s %3.0fs elapsed, ~%3.0fs left"
          % (index, total, label, detail, elapsed, left), flush=True)


def isp_server():
    for line in L.read_lines(os.path.join(L.STATE, "isp-dns.txt")):
        return line.split()[0]
    return "192.168.1.1"


def timed_dns(server, name, rounds=3):
    times = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        answers = L.udp_query(server, name, timeout=4)
        if not answers:
            continue
        times.append((time.perf_counter() - t0) * 1000.0)
        last = answers[0]
    if not times:
        return None, None
    return round(statistics.median(times), 1), last


def timed_tls(ip, host, rounds=3):
    ctx = ssl.create_default_context()
    times = []
    for _ in range(rounds):
        try:
            t0 = time.perf_counter()
            with socket.create_connection((ip, 443), timeout=6) as raw:
                with ctx.wrap_socket(raw, server_hostname=host):
                    times.append((time.perf_counter() - t0) * 1000.0)
        except Exception:
            return None
    return round(statistics.median(times), 1) if times else None


def blocked_cost(ip, name, timeout=10):
    """Time a TLS attempt to the block page, including the wait before it gives up.

    This is the number behind "it takes a minute": the browser is not slow to resolve, it
    is sitting on a connection that will never complete.
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    t0 = time.perf_counter()
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=name):
                return round((time.perf_counter() - t0) * 1000.0, 1), True
    except Exception:
        return round((time.perf_counter() - t0) * 1000.0, 1), False


def path_ms(server, name):
    """DNS at one server, then TLS to what it answered: (dns, tls, total, ip)."""
    dns_ms, ip = timed_dns(server, name)
    tls_ms = timed_tls(ip, name) if ip else None
    total = round((dns_ms or 0) + (tls_ms or 0), 1) if (dns_ms and tls_ms) else None
    return dns_ms, tls_ms, total, ip


def measure(name, routed=False):
    """Three columns, which is what the decision actually needs.

    unrouted - the ISP resolver, i.e. what this PC would do without the project
    via app  - the local resolver, i.e. what it does now
    blocked  - the ISP answer for a name that is not promoted yet, TLS included: the cost
               of the first visit before anything catches up
    """
    isp = isp_server()
    u_dns, u_tls, u_total, u_ip = path_ms(isp, name)
    a_dns, a_tls, a_total, a_ip = path_ms("127.0.0.1", name)
    # same path again, cache warm: what a repeat lookup costs once the resolver has it
    c_dns, c_ip = timed_dns("127.0.0.1", name)
    c_tls = a_tls
    c_total = round((c_dns or 0) + (c_tls or 0), 1) if (c_dns and c_tls) else None
    # A routed name never asks the ISP resolver, so timing the block page for it would be
    # ten seconds spent measuring a path this name does not take.
    blocked_ms, blocked_ok = (None, False) if routed else (
        blocked_cost(u_ip, name) if u_ip else (None, False))
    return {
        "domain": name,
        "unrouted": {"dns": u_dns, "tls": u_tls, "total": u_total, "ip": u_ip},
        "via_app": {"dns": a_dns, "tls": a_tls, "total": a_total, "ip": a_ip},
        "cached": {"dns": c_dns, "tls": c_tls, "total": c_total, "ip": c_ip},
        "blocked": {"total": blocked_ms, "ok": blocked_ok, "ip": u_ip},
        "delta": None if (u_total is None or a_total is None) else round(a_total - u_total, 1),
    }


def doh_query(url, name, timeout=6):
    """One DoH query. Returns (answers, ms) or ([], None)."""
    import urllib.request
    q = L.build_query(name)
    if not q:
        return [], None
    req = urllib.request.Request(url, data=q, method="POST",
                                 headers={"content-type": "application/dns-message",
                                          "accept": "application/dns-message"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
        return L.parse_answers(body), round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception:
        return [], None


def provider_report(names, rounds=3):
    """Which encrypted resolver is fastest for these names, and does it answer correctly."""
    block_ips = set(L.block_ips())
    table = []
    wins = {k: 0 for k in PROVIDERS}
    started = time.time()
    print("comparing %d resolvers over %d name%s - this is the slow one, a few minutes"
          % (len(PROVIDERS), len(names), "" if len(names) == 1 else "s"), flush=True)
    for index, name in enumerate(names, 1):
        row = {"domain": name, "providers": {}}
        for label, url in PROVIDERS.items():
            times, answers = [], []
            for _ in range(rounds):
                a, ms = doh_query(url, name)
                if ms is not None:
                    times.append(ms)
                    answers = a
            if not times:
                row["providers"][label] = {"ms": None, "answers": [], "blocked": None}
                continue
            blocked = any(ip in block_ips for ip in answers)
            row["providers"][label] = {
                "ms": round(statistics.median(times), 1),
                "answers": answers[:2],
                "blocked": blocked,
            }
        good = {k: v["ms"] for k, v in row["providers"].items()
                if v["ms"] is not None and not v["blocked"]}
        if good:
            best = min(good, key=good.get)
            row["best"] = best
            wins[best] += 1
        table.append(row)
        elapsed = time.time() - started
        print("[%2d/%d] %-24s best %-10s %3.0fs elapsed, ~%3.0fs left"
              % (index, len(names), name, row.get("best", "none"), elapsed,
                 (elapsed / index) * (len(names) - index)), flush=True)
    return table, wins


def print_providers(rows, wins):
    labels = list(PROVIDERS)
    print("%-18s %s   best" % ("domain", "".join("%12s" % l for l in labels)))
    for r in rows:
        cells = []
        for l in labels:
            p = r["providers"][l]
            if p["ms"] is None:
                cells.append("%12s" % "fail")
            elif p["blocked"]:
                cells.append("%12s" % "BLOCKED")
            else:
                cells.append("%12.1f" % p["ms"])
        print("%-18s %s   %s" % (r["domain"], "".join(cells), r.get("best", "-")))
    print()
    print("fastest per domain: " + ", ".join("%s %d" % (k, v) for k, v in wins.items() if v))


def main(argv):
    as_json = "--json" in argv
    names = [a for a in argv if not a.startswith("-")] or DEFAULT

    if "--providers" in argv:
        rows, wins = provider_report(names)
        if as_json:
            print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": rows, "wins": wins}, indent=2))
        else:
            print_providers(rows, wins)
        L.save_json(os.path.join(L.STATE, "providers.json"),
                    {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": rows, "wins": wins})
        return 0

    if not as_json:
        print("measuring %d name%s, four paths each: unrouted, via this project, cached, blocked"
              % (len(names), "" if len(names) == 1 else "s"))
        print("the blocked column waits out a timeout, but only for names not routed yet")
        print()
    routed_now = set(d.lower() for d in L.read_lines(L.BLOCKED))
    rows, started = [], time.time()
    for i, n in enumerate(names, 1):
        r = measure(n, routed=L.registrable(n) in routed_now)
        rows.append(r)
        if not as_json:
            progress(i, len(names), n, started, r)

    routed = set(d.lower() for d in L.read_lines(L.BLOCKED))
    for r in rows:
        r["routed"] = L.registrable(r["domain"]) in routed

    if as_json:
        print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": rows}, indent=2))
    else:
        def c(section, routed=False):
            if routed and section.get("total") is None:
                return "%12s" % "-"
            """dns/total, because the cache only changes the DNS half."""
            if section.get("total") is None:
                return "%12s" % "fail"
            dns = section.get("dns")
            mark = "" if section.get("ok", True) else "*"
            if dns is None:
                return "%12s" % ("%.0f%s" % (section["total"], mark))
            return "%12s" % ("%.0f/%.0f%s" % (dns, section["total"], mark))

        print("%-20s %13s %13s %13s %13s" % ("domain", "unrouted", "via app", "cached", "blocked"))
        print("%-20s %13s %13s %13s %13s" % ("", "dns/total", "dns/total", "dns/total", "ms"))
        for r in rows:
            print("%-20s %s %s %s %s" % (r["domain"], c(r["unrouted"]), c(r["via_app"]),
                                         c(r["cached"]), c(r["blocked"], r["routed"])))
        print()
        print("unrouted = ISP resolver   via app = this project (cold)   cached = repeat lookup")
        print("blocked  = the ISP answer for an unpromoted name: what the browser sits on before it gives up")
        print("           a '-' means the name is already routed, so that path is never taken")
        print("a 'fail' in unrouted means the ISP resolver handed back the block page")
        print("dns of 0 means the resolver already had the name cached; a first lookup pays one")
        print("DoH round trip (~40-70 ms) and is cached after that")

    L.save_json(STATE_FILE, {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": rows})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
