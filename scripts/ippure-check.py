#!/usr/bin/env python3
"""For every passer of screen.py, query IPPure through its pinned proxy and
report real residential-ness + fraud score.  Writes passers-ippure.json."""
import json, os, subprocess, sys

sys.path.insert(0, "/tmp/free-home-line/scripts")
import screen  # noqa: E402

OUT = "/opt/claudette-proxy/passers-ippure.json"

def ippure_via(host, port, token):
    out = subprocess.run(
        ["curl", "-sS", "-m", "40", "--proxy", f"http://{host}:{port}",
         "--proxy-user", f"{token}:", "https://my.ippure.com/v1/info"],
        capture_output=True, text=True, timeout=60)
    try:
        return json.loads(out.stdout)
    except Exception:
        return {"raw": out.stdout[:200], "err": out.stderr[:200]}

def main():
    results = json.load(open(screen.RESULTS))
    passers = [r for r in results if r.get("round2_pass")]
    store = json.load(open(OUT)) if os.path.exists(OUT) else {}
    screen.cleanup_proxies()
    for rec in passers:
        ip = rec["exit_ip"]
        if ip in store and "fraudScore" in store[ip]:
            print(ip, "cached", store[ip].get("fraudScore"), store[ip].get("isResidential"), flush=True)
            continue
        r = screen.create_proxy(rec["provider_client_id"])
        if r.get("error") or not r.get("client_id"):
            print(ip, "create failed", (r.get("error") or {}).get("message"), flush=True)
            store[ip] = {"error": "create failed"}
            json.dump(store, open(OUT, "w"), indent=2)
            continue
        pcr = r["proxy_config_result"]
        info = ippure_via(pcr["proxy_host"], pcr["http_proxy_port"], pcr["auth_token"])
        egress = screen.egress_ip(pcr["proxy_host"], pcr["http_proxy_port"], pcr["auth_token"])
        rec2 = {
            "exit_ip": ip, "egress_now": egress,
            "fraudScore": info.get("fraudScore"), "isResidential": info.get("isResidential"),
            "isBroadcast": info.get("isBroadcast"), "asOrganization": info.get("asOrganization"),
            "city": info.get("city"), "region": info.get("region"),
            "scamalytics": (rec.get("scamalytics") or {}).get("fraud_score"),
            "ping0": rec.get("ping0"),
            "provider_client_id": rec["provider_client_id"],
            "est_bps": rec.get("est_bps"),
            "hostname": rec.get("hostname"),
        }
        store[ip] = rec2
        json.dump(store, open(OUT, "w"), indent=2)
        print(json.dumps(rec2, ensure_ascii=False), flush=True)
        screen.remove_proxy(r["client_id"])
    print("IPPURE_CHECK_DONE", flush=True)

if __name__ == "__main__":
    main()
