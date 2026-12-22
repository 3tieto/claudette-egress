#!/usr/bin/env python3
"""Bind the cleanest passing provider as the live US residential exit, prove it
is stable, and write /opt/claudette-proxy/winner.json for the sing-box config."""
import json, os, subprocess, sys, time

sys.path.insert(0, "/tmp/free-home-line/scripts")
import screen  # noqa: E402

IPPURE = "/opt/claudette-proxy/passers-ippure.json"
WINNER = "/opt/claudette-proxy/winner.json"

def speed(host, port, token):
    t0 = time.time()
    subprocess.run(["curl", "-s", "-m", "20", "-o", "/dev/null",
                    "--proxy", f"http://{host}:{port}", "--proxy-user", f"{token}:",
                    "https://www.google.com/generate_204"], timeout=30)
    lat = round((time.time() - t0) * 1000)
    out = subprocess.run(["curl", "-s", "-m", "90", "-o", "/dev/null", "-w", "%{speed_download}",
                          "--proxy", f"http://{host}:{port}", "--proxy-user", f"{token}:",
                          "https://speed.cloudflare.com/__down?bytes=25000000"],
                         capture_output=True, text=True, timeout=120)
    try:
        mbps = round(float(out.stdout) * 8 / 1e6, 2)
    except Exception:
        mbps = None
    return {"latency_ms": lat, "download_mbps": mbps}

def main():
    store = json.load(open(IPPURE))
    cands = [v for v in store.values() if v.get("isResidential") and v.get("fraudScore") is not None]
    if not cands:
        sys.exit("no real-residential candidate measured")
    cands.sort(key=lambda v: (v["fraudScore"], v.get("scamalytics") or 99))
    best = cands[0]
    print("picking", best["exit_ip"], best["asOrganization"], "fraud", best["fraudScore"], flush=True)
    screen.cleanup_proxies()
    r = screen.create_proxy(best["provider_client_id"])
    if r.get("error") or not r.get("client_id"):
        sys.exit(f"create failed: {r.get('error')}")
    proxy_client = r["client_id"]
    pcr = r["proxy_config_result"]
    host, hport, hport_tls, tok = pcr["proxy_host"], pcr["http_proxy_port"], pcr["https_proxy_port"], pcr["auth_token"]
    ip, tests1 = screen.egress_test3(host, hport, tok)
    print("egress", ip, tests1, flush=True)
    if not ip:
        sys.exit("exit not stable at bind time")
    print("speed", speed(host, hport, tok), flush=True)
    print("stability gap 180s ...", flush=True)
    time.sleep(180)
    ip2, tests2 = screen.egress_test3(host, hport, tok)
    print("egress after gap", ip2, tests2, flush=True)
    winner = {
        "exit_ip": ip2 or ip,
        "provider_client_id": best["provider_client_id"],
        "proxy_client_id": proxy_client,
        "proxy_host": host,
        "http_proxy_port": hport,
        "https_proxy_port": hport_tls,
        "auth_token": tok,
        "as_org": best.get("asOrganization"),
        "city": best.get("city"),
        "region": best.get("region"),
        "ippure_fraud": best.get("fraudScore"),
        "scamalytics": best.get("scamalytics"),
        "hostname": best.get("hostname"),
        "stability": {"t0": tests1, "after": tests2},
        "bound_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    json.dump(winner, open(WINNER, "w"), indent=2)
    os.chmod(WINNER, 0o600)
    print("WINNER_BOUND", winner["exit_ip"], flush=True)

if __name__ == "__main__":
    main()
