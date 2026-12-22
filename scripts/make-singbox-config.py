#!/usr/bin/env python3
"""Generate the sing-box config for the residential-egress namespace.

Reads the pinned exit from the private conf file:
    /opt/claudette-proxy/conf/exit-winner.conf   (KEY=VALUE, override with EXIT_CONF=...)
Writes the sing-box config to:
    /opt/claudette-proxy/sing-box.json           (override with SINGBOX_OUT=...)
"""
import json
import os
import socket

CONF = os.environ.get("EXIT_CONF", "/opt/claudette-proxy/conf/exit-winner.conf")
OUT = os.environ.get("SINGBOX_OUT", "/opt/claudette-proxy/sing-box.json")
TUN_ADDR = os.environ.get("TUN_ADDR", "172.19.0.1/30")
PRIVATE_CIDRS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"]


def read_conf(path):
    vals = {}
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"')
    return vals


def exclude_cidrs():
    """mesh + veth subnets must bypass the TUN (sshd has to answer over them)"""
    egress = os.environ.get("EGRESS_CONF", "/opt/claudette-proxy/conf/egress.conf")
    out = []
    if os.path.exists(egress):
        e = read_conf(egress)
        mesh = e.get("MESH_ADDR")
        if mesh:
            out.append(".".join(mesh.split(".")[:2]) + ".0.0/16")
        if e.get("SUBNET"):
            out.append(e["SUBNET"])
    return out


def main():
    c = read_conf(CONF)
    host = c["EXIT_PROXY_HOST"]
    port = int(c["EXIT_PROXY_HTTPS_PORT"])
    token = c["EXIT_AUTH_TOKEN"]
    ip = socket.gethostbyname(host)
    sni = f"{token.lower()}.{host}"
    cfg = {
        "log": {"level": "warn", "output": "/opt/claudette-proxy/sing-box.log"},
        "dns": {
            "strategy": "ipv4_only",
            "servers": [{"type": "https", "tag": "remote", "server": "1.1.1.1", "detour": "ur"}],
        },
        "inbounds": [
            {
                "type": "tun",
                "tag": "tun-in",
                "address": [TUN_ADDR],
                "auto_route": True,
                "strict_route": False,
                "mtu": 1400,
                "route_exclude_address": exclude_cidrs(),
            }
        ],
        "outbounds": [
            {
                "type": "http",
                "tag": "ur",
                "server": ip,
                "server_port": port,
                "tls": {"enabled": True, "server_name": sni},
            },
            {"type": "direct", "tag": "direct"},
        ],
        "route": {
            "auto_detect_interface": True,
            "default_domain_resolver": "remote",
            "final": "ur",
            "rules": [
                {"protocol": "dns", "action": "hijack-dns"},
                {"port": 53, "action": "hijack-dns"},
                {"ip_cidr": PRIVATE_CIDRS, "outbound": "direct"},
            ],
        },
    }
    json.dump(cfg, open(OUT, "w"), indent=2)
    print(f"wrote {OUT}: proxy={ip} ({host}):{port} sni={sni.split('.')[0][:6]}... exit={c.get('EXIT_IP','?')}")


if __name__ == "__main__":
    main()
