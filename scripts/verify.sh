#!/usr/bin/env bash
# Quick health check of the residential egress path.  Values come from the
# private conf files (see /opt/claudette-proxy/conf/).
set -uo pipefail
. "${EGRESS_CONF:-/opt/claudette-proxy/conf/egress.conf}"
. "${EXIT_CONF:-/opt/claudette-proxy/conf/exit-winner.conf}"
say() { printf '%s\n' "$*"; }

say "== namespace $NETNS"
ip netns list | grep -q "^$NETNS" && say "present" || say "MISSING"
say "== sing-box"
pgrep -af 'sing-box run' | head -2 || say "not running"
say "== egress IP from inside the namespace"
IP=$(timeout 15 /opt/claudette-proxy/ns-exec.sh "$NETNS" curl -sS --max-time 12 'https://api.ipify.org' 2>/dev/null || true)
say "${IP:-<curl failed>}"
if [ -n "${IP:-}" ]; then
  [ "$IP" = "$EXIT_IP" ] && say "matches pinned exit ($EXIT_IP)" || say "WARNING: expected $EXIT_IP"
  timeout 15 curl -sS --max-time 12 "http://ip-api.com/json/${IP}?fields=status,countryCode,regionName,city,isp,org,as,proxy,hosting"
  say
fi
say "== namespace sshd"
timeout 10 ip netns exec "$NETNS" ss -tlnp 2>/dev/null | grep -E ':22 ' | head -2 || say "not listening"
say "== host egress (must be the plain datacenter IP, i.e. unchanged)"
timeout 8 curl -sS --max-time 6 'https://api.ipify.org'; say
