#!/bin/sh
# ns-exec.sh <netns> <command...>
# Run a command inside the namespace with the namespace's own resolver config:
#   - /etc/resolv.conf  (bind mounted by `ip netns exec` from /etc/netns/<ns>/)
#   - /etc/nsswitch.conf (ours: plain DNS, no nss-resolve / nss-mymachines, which
#     would block on 127.0.0.53 / host varlink sockets that the namespace lacks)
set -e
NS=$1
shift
exec /run/current-system/sw/bin/ip netns exec "$NS" \
  /run/current-system/sw/bin/unshare -m /bin/sh -c '
    mount --bind /opt/claudette-proxy/nsswitch.conf /etc/nsswitch.conf 2>/dev/null || true
    exec "$@"
  ' sh "$@"
