#!/usr/bin/env bash
# sing-box inside the namespace announces its TUN address as a DNS server through
# systemd-resolved's D-Bus API.  Ifindexes are per-netns, so resolved (running in
# the host namespace) can apply that to an unrelated host link, which then makes
# the whole host lose DNS.  Clear any such per-link DNS on the host links we use.
set -u
if [ "$#" -eq 0 ]; then
  set -- et0 veth-claude-h
fi
for link in "$@"; do
  resolvectl dns "$link" '' >/dev/null 2>&1 || true
  resolvectl domain "$link" '' >/dev/null 2>&1 || true
  resolvectl default-route "$link" no >/dev/null 2>&1 || true
done
