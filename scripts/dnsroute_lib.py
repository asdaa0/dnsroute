"""Shared helpers: block-IP list, domain promotion, Windows NRPT reconciliation."""
import contextlib
import json
import os
import re
import subprocess
import time

import config as C

# Two layouts, one set of names: <install>\bin\scripts\ here, <install>\ for the files a
# person edits. config.py decides which, so nothing below has to care.
ROOT = C.ROOT              # the program
DATA = C.DATA              # settings, list, tunnels, logs, state - one folder that survives
BIN = C.BIN
STATE = C.STATE
LOGS = C.LOGS
BLOCKED = C.BLOCKED_FILE
KNOWN_IPS = os.path.join(BIN, "known_block_ips.txt")
CANDIDATES = os.path.join(STATE, "learn-candidates.txt")
KINDS = os.path.join(LOGS, "blocked-kinds.txt")


def setting(name):
    return C.get(name)


def is_on(name):
    return C.on(name)
RULE_COMMENT = "dnsroute"
ROOT_NS = "."          # the namespace that covers every name no other rule matches

# Never promote these: local, reverse, overlay or Windows connectivity checks.
SKIP_SUFFIX = (".local", ".localdomain", ".lan", ".home", ".home.arpa", ".arpa",
               ".ts.net", ".invalid", ".onion", ".test", ".example")
SKIP_EXACT = {"localhost", "wpad", "isatap", "localhost.localdomain",
              "www.msftconnecttest.com", "msftconnecttest.com", "www.msftncsi.com",
              "dns.msftncsi.com", "teredo.ipv6.microsoft.com"}

# Multi-label public suffixes that occur on this network.
MULTI_SUFFIX = {"com.tr", "net.tr", "org.tr", "gov.tr", "edu.tr", "av.tr", "bel.tr",
                "biz.tr", "info.tr", "k12.tr", "name.tr", "tv.tr", "web.tr", "gen.tr",
                "pol.tr", "mil.tr", "co.uk", "org.uk", "ac.uk", "co.jp", "ne.jp",
                "com.au", "net.au", "org.au", "co.nz", "com.br", "co.za", "com.de"}


@contextlib.contextmanager
def locked(name="apply.lock", wait=45.0):
    """One writer at a time.

    The apply task, the keep-alive task and a tray click can all call reconcile() within a
    second of each other. Each takes a snapshot of the rules, decides what is missing, and
    adds it - so two of them together add everything twice. That is what a lock is for.
    A lock left behind by a killed process is ignored after a minute.
    """
    os.makedirs(STATE, exist_ok=True)
    path = os.path.join(STATE, name)
    deadline = time.time() + wait
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) > 60:
                    os.remove(path)          # a dead process left it
                    continue
            except OSError:
                pass
            if time.time() > deadline:
                log("apply.log", "lock still held after %.0fs; going ahead" % wait)
                break
            time.sleep(0.2)
    try:
        yield
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def log(name, msg):
    os.makedirs(LOGS, exist_ok=True)
    path = os.path.join(LOGS, name)
    try:
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
            os.replace(path, path + ".1")
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as f:
        f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))


def read_lines(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.split("#")[0].strip()
                if line:
                    out.append(line)
    except FileNotFoundError:
        pass
    return out


def block_ips():
    ips = set()
    for line in read_lines(KNOWN_IPS):
        m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line)
        if m:
            ips.add(m.group(1))
    return ips


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


# A hostname, and nothing else. Everything that reaches a `powershell -Command` string goes
# through this first: the list is hand-edited, the watcher appends names it saw in DNS answers,
# and a name is pasted inside single quotes on a command line - so a name is a trust boundary,
# not a string. A dot is not enough: `a';Start-Process calc;'b` has a dot.
NAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


def clean_name(name):
    """The name as it will be used, or None when it is not a hostname.

    A leading `*.` is accepted and dropped: the suffix rule that covers subdomains is added
    separately, so a hand-written wildcard means the same thing as the bare domain.
    """
    n = (name or "").strip().lower().rstrip(".")
    if n.startswith("*."):
        n = n[2:]
    if not n or len(n) > 253 or not NAME_RE.match(n):
        return None
    if re.fullmatch(r"[\d.]+", n):
        return None          # an address, not a name: a namespace of digits routes nothing
    return n


def skip_name(name):
    n = (name or "").strip().lower().rstrip(".")
    if n.startswith("*."):
        n = n[2:]
    if not n or "." not in n or n in SKIP_EXACT:
        return True
    if re.fullmatch(r"[\d.]+", n):
        return True
    if not NAME_RE.match(n):
        return True          # not a hostname: it never gets near a command line
    return n.endswith(SKIP_SUFFIX)


def registrable(name):
    """discord.com from cdn.discordapp.com style names, honouring known multi-label suffixes."""
    labels = name.lower().rstrip(".").split(".")
    if len(labels) < 2:
        return name.lower()
    two = ".".join(labels[-2:])
    if two in MULTI_SUFFIX and len(labels) >= 3:
        return ".".join(labels[-3:])
    return two


# ------------------------------------------------------------------ NRPT

def run_ps(command, timeout=60):
    """Run one PowerShell expression, return stdout (empty string on failure)."""
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.stdout.strip()
    except Exception as e:
        log("watcher.log", "powershell failed: %s" % e)
        return ""


def nrpt_rules():
    """{namespace: [rule_guids]} for the rules this project owns.

    Namespace and Name are string arrays, and PowerShell renders them as {a,b}; the
    braces are stripped on both sides here so a domain can never be mistaken for a
    missing rule and added a second time.
    """
    out = run_ps(
        "Get-DnsClientNrptRule | Where-Object { $_.Comment -eq '%s' } | "
        "ForEach-Object { \"{0}|{1}\" -f ($_.Namespace -join ','), ($_.Name -join ',') }" % RULE_COMMENT)
    rules = {}
    for line in out.splitlines():
        if "|" not in line:
            continue
        ns, guid = line.rsplit("|", 1)
        ns = ns.strip().strip("{}").strip().lower()
        guid = guid.strip().strip("{}").strip()
        if ns:
            rules.setdefault(ns, []).append(guid)
    return rules


def nrpt_namespaces(domain):
    """An NRPT namespace matches exactly, so a domain needs two rules: the name itself
    and the '.name' suffix form that covers every subdomain. Measured: a rule for
    '4cdn.org' alone leaves 'i.4cdn.org' on the block page; '.4cdn.org' fixes it."""
    return [domain, "." + domain]


def nrpt_remove(guid):
    """Remove one rule by its GUID. Returns True when it is gone afterwards.

    The -Name parameter wants the brace-wrapped form; a rule left behind by a half-finished
    removal is retried by namespace, because a rule that stays when it should not is what
    makes "pause" look like it did nothing.
    """
    run_ps("Remove-DnsClientNrptRule -Name '{%s}' -Force -ErrorAction SilentlyContinue" % guid)
    left = run_ps("Get-DnsClientNrptRule | Where-Object { $_.Name -contains '{%s}' } | "
                  "ForEach-Object { $_.Name }" % guid)
    return not left.strip()


# A rule for the root namespace covers every name that no more specific rule matches. It is
# what makes "route all domains" independent of the adapter's DNS setting, so a VPN keeps its
# own resolver and still gets every lookup sent through here. Verified on this machine: with
# the adapter pointed at an unreachable address, resolution fails until this rule is added
# and succeeds immediately after.


def root_rule_present():
    return ROOT_NS in nrpt_rules()


def root_rule_add():
    """True only if the rule is there afterwards, not if the command said so."""
    run_ps("Add-DnsClientNrptRule -Namespace '%s' -NameServers '127.0.0.1' "
           "-Comment '%s' -ErrorAction SilentlyContinue" % (ROOT_NS, RULE_COMMENT))
    return root_rule_present()


def root_rule_remove():
    """Returns how many root rules were removed, in one call."""
    return nrpt_remove_matching("-Namespace '%s'" % ROOT_NS)


def nrpt_remove_matching(where):
    """Remove every rule we own that matches a PowerShell condition, in a single call.

    Removing them one at a time meant one PowerShell process per rule, which took about
    eighteen seconds for a full list - long enough that "pause" looked like it had failed.
    """
    out = run_ps("$n = 0; Get-DnsClientNrptRule | Where-Object { $_.Comment -eq '%s' } | "
                 "Where-Object { %s } | ForEach-Object { Remove-DnsClientNrptRule -Name $_.Name "
                 "-Force -ErrorAction SilentlyContinue; $n++ }; $n" % (RULE_COMMENT, where))
    try:
        return int((out or "0").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0


def nrpt_remove_all():
    """Every rule this project owns. Used by pause, which must leave nothing behind."""
    return nrpt_remove_matching("$true")


def flush_dns():
    subprocess.run(["ipconfig", "/flushdns"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def reconcile():
    """Make the NRPT table match blocked-domains.txt. Returns (added, removed).

    Each listed domain needs two rules (name and '.name'), so the comparison is done on
    namespaces while the domain list stays human-editable.
    """
    domains = []
    for d in read_lines(BLOCKED):
        d = d.lower().strip()
        if d and not skip_name(d) and d not in domains:
            domains.append(d)

    wanted = set()
    for d in domains:
        wanted.update(nrpt_namespaces(d))

    with locked():
        return _reconcile_locked(wanted)


def _reconcile_locked(wanted):
    have = nrpt_rules()
    added = removed = 0

    missing = [ns for ns in sorted(wanted) if not have.get(ns)]
    # belt and braces at the exact place the string is built: a namespace has to be a hostname
    # (or the '.name' suffix form of one) before it is interpolated into a command
    missing = [ns for ns in missing if NAME_RE.match(ns.lstrip("."))]
    if missing:
        # one process for all of them: an install adds 26 rules and each call costs ~0.7 s.
        # The result is then read back rather than taken on trust - a script that ends by
        # printing "ok" says nothing about whether Windows accepted the rule.
        script = "; ".join("Add-DnsClientNrptRule -Namespace '%s' -NameServers '127.0.0.1' "
                           "-Comment '%s' -ErrorAction SilentlyContinue" % (ns, RULE_COMMENT)
                           for ns in missing)
        run_ps(script)
        have = nrpt_rules()
        added = sum(1 for ns in missing if have.get(ns))
        if added < len(missing):
            log("watcher.log", "nrpt add failed for %d of %d namespaces (permissions?)"
                % (len(missing) - added, len(missing)))

    for ns in sorted(wanted):
        guids = have.get(ns, [])
        if not guids:
            continue
        # duplicate rules for one namespace: keep the first, drop the rest
        for extra in guids[1:]:
            nrpt_remove(extra)
            removed += 1

    for ns, guids in have.items():
        if ns == ROOT_NS:
            continue          # added and removed by apply.py, never by the domain list
        if ns not in wanted:
            for guid in guids:
                nrpt_remove(guid)
                removed += 1

    if added or removed:
        flush_dns()
    return added, removed


def promote(domain):
    """Add a domain to the source of truth, then sync NRPT. Returns True if it was new.

    Always recorded, whatever the scope, unless recording is switched off: the list is the
    record of what this network blocks, and it is what the routing falls back to.
    """
    if not is_on("background.record"):
        return False
    domain = domain.lower().strip().rstrip(".")
    if skip_name(domain):
        return False
    existing = {d.lower() for d in read_lines(BLOCKED)}
    if domain in existing:
        return False
    with open(BLOCKED, "a", encoding="utf-8") as f:
        f.write("%s\n" % domain)
    log("watcher.log", "promoted %s" % domain)
    return True


# ------------------------------------------------------------------ DNS + TLS

def _skip_name(data, i):
    """Advance past a DNS name. Returns the index after it, or None if the packet is short."""
    while True:
        if i >= len(data):
            return None
        length = data[i]
        if length == 0:
            return i + 1
        if length & 0xC0 == 0xC0:          # compression pointer ends the name
            return i + 2
        i += length + 1


def parse_answers(data, rtype_wanted=1):
    """A records from a DNS response message. Bounds-safe; returns [] on a short packet."""
    import struct
    if len(data) < 12:
        return []
    qdcount, ancount = struct.unpack(">HH", data[4:8])
    i = 12
    for _ in range(qdcount):
        i = _skip_name(data, i)
        if i is None or i + 4 > len(data):
            return []
        i += 4
    out = []
    for _ in range(ancount):
        i = _skip_name(data, i) if i is not None else None
        if i is None or i + 10 > len(data):
            break
        rtype_i, _, _, rdlen = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        if i + rdlen > len(data):
            break
        if rtype_i == rtype_wanted and rdlen == 4:
            out.append(".".join(str(b) for b in data[i:i + 4]))
        i += rdlen
    return out


def build_query(name, rtype=1):
    import random
    import struct
    tid = random.randint(0, 65535)
    q = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for part in name.rstrip(".").split("."):
        if not part:
            return b""
        q += bytes([len(part)]) + part.encode("idna")
    return q + b"\x00" + struct.pack(">HH", rtype, 1)


def udp_query(server, name, rtype=1, timeout=4):
    """Plain DNS query to one server. Returns the A records as a list ([] on any failure)."""
    import socket
    q = build_query(name, rtype)
    if not q:
        return []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        try:
            s.sendto(q, (server, 53))
            data, _ = s.recvfrom(4096)
        finally:
            s.close()
    except Exception:
        return []
    return parse_answers(data, rtype)


def tls_cert_matches(ip, host, timeout=6):
    """True if the address presents a valid certificate for host, False if it does not."""
    import socket
    import ssl
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host):
                return True
    except ssl.SSLCertVerificationError:
        return False
    except Exception:
        return None
