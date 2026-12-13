"""vpn - route the names this network blocks through a WireGuard config, nothing else.

One config at a time. The user drops .conf files into the folder named in
state/vpn-dir.txt; each one becomes a routing scope in the tray.

The config is never installed as it is. A derived copy is written next to it with
AllowedIPs replaced by the addresses of the blocked names, because AllowedIPs is both the
crypto selector and the route table: leaving it at 0.0.0.0/0 would take the default route
and send every packet through the tunnel, which is exactly what this must not do.

    python scripts\\vpn.py list
    python scripts\\vpn.py status
    python scripts\\vpn.py set <name>     install the tunnel for <name>
    python scripts\\vpn.py off            remove any tunnel this project installed
"""
import glob
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import dnsroute_lib as L

KINDS = L.KINDS
PREFIX = "dnsroute-"
LOG = "vpn.log"


def config_dir():
    """vpn.dir from dnsroute.toml, which defaults to configs\\ inside the install folder."""
    return C.vpn_dir()


def enabled():
    """Whether the vpn lines belong in the menu at all.

    auto: only when there is a config to route through, so an empty folder shows nothing.
    always: shown regardless, for somebody about to drop one in.
    never: hidden whatever is in the folder.
    """
    mode = C.get("vpn.show").lower()
    if mode == "never":
        return False
    if mode == "always":
        return True
    return bool(configs())


def configs():
    return sorted(glob.glob(os.path.join(config_dir(), "*.conf")))


def name_of(path):
    return os.path.splitext(os.path.basename(path))[0]


def tunnel_of(path):
    return PREFIX + name_of(path)


def wireguard_exe():
    for path in (r"C:\Program Files\WireGuard\wireguard.exe",
                 r"C:\Program Files (x86)\WireGuard\wireguard.exe"):
        if os.path.exists(path):
            return path
    for path in os.environ.get("PATH", "").split(os.pathsep):
        cand = os.path.join(path, "wireguard.exe")
        if os.path.exists(cand):
            return cand
    return None


def blocked_names():
    """Names the network blocks below DNS, from the kinds file.

    A dns block is already solved by the resolver, so tunnelling it would add a hop for
    nothing. Only sni and ip blocks need the tunnel.
    """
    names = []
    try:
        with open(KINDS, encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[1] in ("sni", "ip") and parts[0] not in names:
                    names.append(parts[0])
    except OSError:
        pass
    return names


def blocked_ips():
    ips = []
    for name in blocked_names():
        try:
            for ip in L.udp_query("127.0.0.1", name, timeout=3.0):
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip) and ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
    return ips


def read_conf(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def derive(path):
    """Write the copy that is actually installed, with AllowedIPs narrowed to the blocks."""
    ips = blocked_ips()
    if not ips:
        return None, "no sni or ip blocked names to route yet"
    text = read_conf(path)
    lines = []
    for line in text.splitlines():
        if re.match(r"^\s*AllowedIPs\s*=", line, re.I):
            lines.append("AllowedIPs = " + ", ".join(ip + "/32" for ip in ips))
        elif re.match(r"^\s*DNS\s*=", line, re.I):
            continue                      # the resolver decides DNS, not the tunnel
        else:
            lines.append(line)
    if not any(l.startswith("AllowedIPs") for l in lines):
        lines.append("AllowedIPs = " + ", ".join(ip + "/32" for ip in ips))
    out = os.path.join(config_dir(), tunnel_of(path) + ".conf")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    L.log(LOG, "derived %s for %d address(es)" % (os.path.basename(out), len(ips)))
    return out, None


def installed_tunnels():
    p = subprocess.run(["sc.exe", "query", "type=", "service", "state=", "all"],
                       capture_output=True, text=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return [m.group(1) for m in re.finditer(r"SERVICE_NAME: (WireGuardTunnel\$\S+)",
                                            p.stdout or "", re.I)]


def remove_all():
    exe = wireguard_exe()
    removed = []
    for svc in installed_tunnels():
        tunnel = svc.split("$", 1)[1]
        if not tunnel.startswith(PREFIX):
            continue
        if exe:
            subprocess.run([exe, "/uninstalltunnelservice", tunnel],
                           capture_output=True, timeout=90,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            removed.append(tunnel)
    if removed:
        L.log(LOG, "removed tunnel(s): " + ", ".join(removed))
    return removed


def set_mode(name):
    path = os.path.join(config_dir(), name + ".conf") if not name.endswith(".conf") else os.path.join(config_dir(), name)
    if not os.path.exists(path):
        return "no config named " + name
    exe = wireguard_exe()
    if not exe:
        return ("the WireGuard client is not installed, so no tunnel can be created yet "
                "(config kept, nothing changed)")
    derived, err = derive(path)
    if err:
        return err
    remove_all()
    p = subprocess.run([exe, "/installtunnelservice", derived],
                       capture_output=True, text=True, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        L.log(LOG, "install failed: " + (p.stderr or p.stdout or "")[:200])
        return "could not start the tunnel: " + (p.stderr or p.stdout or "unknown error").strip()[:120]
    C.set_value("vpn.config", name_of(path))
    L.log(LOG, "mode: " + name_of(path) + " (" + str(len(blocked_ips())) + " address(es))")
    return None


def clear_mode():
    C.set_value("vpn.config", "")
    return remove_all()


def active():
    return C.get("vpn.config").strip()


def main(argv):
    action = argv[0] if argv else "status"
    if action == "list":
        for path in configs():
            print(name_of(path))
        return 0
    if action == "status":
        print("dir:    " + config_dir())
        print("configs: %d" % len(configs()))
        print("enabled: " + ("yes" if enabled() else "no") +
              (" (vpn.show = " + C.get("vpn.show") + ")" if not configs() else ""))
        print("mode:   " + (active() or "none"))
        print("tunnels: " + (", ".join(installed_tunnels()) or "none"))
        print("blocked names: %d, addresses: %d" % (len(blocked_names()), len(blocked_ips())))
        return 0
    if action == "set":
        if len(argv) < 2:
            print("usage: vpn.py set <name>")
            return 2
        err = set_mode(argv[1])
        print(err or ("tunnel up for " + argv[1]))
        return 1 if err else 0
    if action == "off":
        clear_mode()
        print("tunnels removed")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
