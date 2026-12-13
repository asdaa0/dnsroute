"""watcher - promotes a domain to encrypted DNS the moment Windows sees a block page.

Reads completed DNS queries from the Windows DNS Client event log: no extra queries, no
added latency, and it sees every lookup the machine makes. An answer that is a known
block-page address promotes the registrable domain, which the NRPT table then routes to
the local encrypted resolver.

If the event log cannot be read, it falls back to the DNS client cache for that cycle and
tries the log again next time. Run as a scheduled task at startup (SYSTEM). Writes
state/watcher.json as a heartbeat the tray and the keep-alive task both read.
"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import dnsroute_lib as L
import kinds

LOGNAME = "Microsoft-Windows-DNS-Client/Operational"
STATE_FILE = os.path.join(L.STATE, "watcher.json")
POLL_SECONDS = 3
HEARTBEAT_SECONDS = 15
MAX_FAILURES = 20


def run(args, timeout=30):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None


def read_events(count=300):
    """('ok', xml) | ('empty', '') | ('error', ''). An empty log is not a failure."""
    # /q: must be part of the same argument; split from the query, wevtutil rejects it.
    p = run(["wevtutil", "qe", LOGNAME,
             "/q:*[System[(EventID=3008 or EventID=3020)]]",
             "/rd:true", "/c:%d" % count, "/f:xml"])
    if p is None:
        return "error", ""
    if p.returncode == 0:
        return "ok", p.stdout
    if "No events" in (p.stderr or "") or "No events" in (p.stdout or ""):
        return "empty", ""
    return "error", (p.stderr or "").strip()


def parse_events(xml):
    """[(record_id, query_name, raw_block)] oldest first."""
    out = []
    for block in xml.split("<Event ")[1:]:
        m = re.search(r"<EventRecordID>(\d+)</EventRecordID>", block)
        if not m:
            continue
        n = re.search(r"<Data Name=['\"]QueryName['\"]>(.*?)</Data>", block)
        name = (n.group(1).strip() if n else "").lower().rstrip(".")
        out.append((int(m.group(1)), name, block))
    out.sort(key=lambda t: t[0])
    return out


def cache_blocks(block_ips):
    """Fallback: names in the DNS client cache whose answer is a block-page address."""
    p = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-DnsClientCache | Where-Object { $_.Status -eq 'Success' -and $_.Data } | "
             "ForEach-Object { \"{0}|{1}\" -f $_.Entry, $_.Data }"], timeout=40)
    if p is None:
        return []
    hits = []
    for line in p.stdout.splitlines():
        if "|" not in line:
            continue
        entry, data = line.rsplit("|", 1)
        if any(ip in data for ip in block_ips):
            hits.append(entry.strip().lower().rstrip("."))
    return hits


def main():
    if not C.on("background.watcher"):
        L.log("watcher.log", "background.watcher is off in dnsroute.toml; not starting")
        return 0
    block_ips = L.block_ips()
    if not block_ips:
        L.log("watcher.log", "no block-page addresses configured; nothing to match")
        return 2

    L.log("watcher.log", "start; watching %s for %s" % (LOGNAME, sorted(block_ips)))
    L.reconcile()

    last_id = 0
    status, xml = read_events(1)
    if status == "ok":
        ev = parse_events(xml)
        if ev:
            last_id = ev[-1][0] - 1
    if status != "ok":
        L.log("watcher.log", "event log not readable yet (%s); cache fallback until it is" % status)

    failures = 0
    promoted_total = 0
    last_beat = 0.0
    mode = "eventlog" if status in ("ok", "empty") else "cache"
    last_error = ""

    while True:
        try:
            new_names = []
            status, xml = read_events(300)
            if status in ("ok", "empty"):
                if mode != "eventlog":
                    L.log("watcher.log", "event log readable again; leaving cache mode")
                    mode = "eventlog"
                events = [e for e in parse_events(xml) if e[0] > last_id]
                if events:
                    last_id = events[-1][0]
                for rid, name, raw in events:
                    if not name or L.skip_name(name):
                        continue
                    if any(ip in raw for ip in block_ips):
                        new_names.append(name)
            else:
                if mode != "cache":
                    L.log("watcher.log", "event log error (%s); using DNS client cache" % (xml[:120] or "unknown"))
                    mode = "cache"
                last_error = xml
                new_names = cache_blocks(block_ips)

            added = 0
            for name in new_names:
                if L.promote(L.registrable(name)):
                    if C.on("background.record"):
                        try:
                            kinds.record(L.registrable(name))
                        except Exception:
                            pass
                    added += 1
            if added:
                promoted_total += added
                L.reconcile()

            failures = 0
            now = time.time()
            if now - last_beat > HEARTBEAT_SECONDS:
                last_beat = now
                L.save_json(STATE_FILE, {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "pid": os.getpid(),
                    "mode": mode,
                    "last_record_id": last_id,
                    "promoted_total": promoted_total,
                    "rules": len(L.read_lines(L.BLOCKED)),
                    "last_error": last_error[:200],
                })
            time.sleep(POLL_SECONDS)
        except KeyboardInterrupt:
            return 0
        except Exception as e:
            failures += 1
            L.log("watcher.log", "error (%d/%d): %r" % (failures, MAX_FAILURES, e))
            if failures >= MAX_FAILURES:
                L.log("watcher.log", "giving up after %d failures" % failures)
                return 1
            time.sleep(min(60, POLL_SECONDS * failures))


if __name__ == "__main__":
    sys.exit(main())
