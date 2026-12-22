#!/usr/bin/env bash
# Create an isolated network namespace whose outbound traffic exits through the
# residential proxy (sing-box TUN inside the namespace).  Host routing, the mesh
# interface and the normal sshd on :22 are left untouched.
#
# All node-specific values live in the private conf file:
#   /opt/claudette-proxy/conf/egress.conf   (override with EGRESS_CONF=...)
set -euo pipefail

CONF="${EGRESS_CONF:-/opt/claudette-proxy/conf/egress.conf}"
[ -f "$CONF" ] || { echo "missing $CONF (copy the private .conf repo first)" >&2; exit 1; }
# shellcheck disable=SC1090
. "$CONF"

PATH=/run/current-system/sw/bin:/run/wrappers/bin:$PATH

if ! ip netns list | grep -q "^$NETNS"; then
  ip netns add "$NETNS"
fi

if ! ip link show "$VETH_HOST" >/dev/null 2>&1; then
  ip link add "$VETH_HOST" type veth peer name "$VETH_NS"
  ip link set "$VETH_NS" netns "$NETNS"
fi
ip addr replace "$HOST_IP"/30 dev "$VETH_HOST"
ip link set "$VETH_HOST" up
ip netns exec "$NETNS" ip link set lo up
ip netns exec "$NETNS" ip addr replace "$NS_IP"/30 dev "$VETH_NS"
ip netns exec "$NETNS" ip link set "$VETH_NS" up
ip netns exec "$NETNS" ip route replace default via "$HOST_IP"
# the residential tunnel is IPv4-only; make apps not wait on IPv6
ip netns exec "$NETNS" sysctl -qw net.ipv6.conf.all.disable_ipv6=1 net.ipv6.conf.default.disable_ipv6=1
# send the namespace's :53 queries into the TUN too, so sing-box hijacks them and
# resolves over DoH through the residential exit (no plain-DNS leak from the host)
ip netns exec "$NETNS" ip rule add dport 53 lookup 2022 priority 8999 2>/dev/null || true

# resolver used before/without sing-box (sing-box hijacks :53 when up)
mkdir -p "/etc/netns/$NETNS"
printf 'nameserver 1.1.1.1\n' > "/etc/netns/$NETNS/resolv.conf"

sysctl -qw net.ipv4.ip_forward=1

# host -> namespace: expose the namespace sshd on the mesh address
iptables -t nat -C PREROUTING -d "$MESH_ADDR" -p tcp --dport "$NS_SSH_PORT" \
  -j DNAT --to-destination "$NS_IP":22 2>/dev/null || \
iptables -t nat -A PREROUTING -d "$MESH_ADDR" -p tcp --dport "$NS_SSH_PORT" \
  -j DNAT --to-destination "$NS_IP":22

# EasyTier on the host dials mesh services itself (locally generated traffic),
# so the same DNAT has to exist in OUTPUT for the mesh side to reach the ns sshd.
iptables -t nat -C OUTPUT -d "$MESH_ADDR" -p tcp --dport "$NS_SSH_PORT" \
  -j DNAT --to-destination "$NS_IP":22 2>/dev/null || \
iptables -t nat -A OUTPUT -d "$MESH_ADDR" -p tcp --dport "$NS_SSH_PORT" \
  -j DNAT --to-destination "$NS_IP":22

add_iface_rules() {
  local oif="$1"
  iptables -t nat -C POSTROUTING -s "$SUBNET" -o "$oif" -j MASQUERADE 2>/dev/null || \
  iptables -t nat -A POSTROUTING -s "$SUBNET" -o "$oif" -j MASQUERADE
  iptables -C FORWARD -i "$VETH_HOST" -o "$oif" -j ACCEPT 2>/dev/null || \
  iptables -A FORWARD -i "$VETH_HOST" -o "$oif" -j ACCEPT
  iptables -C FORWARD -i "$oif" -o "$VETH_HOST" -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null || \
  iptables -A FORWARD -i "$oif" -o "$VETH_HOST" -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
}

ip link show "$UPSTREAM_IF" >/dev/null 2>&1 && add_iface_rules "$UPSTREAM_IF"
if ip link show "$MESH_IF" >/dev/null 2>&1; then
  add_iface_rules "$MESH_IF"
  # DNAT'ed sessions arriving on the mesh interface enter FORWARD as NEW; the
  # mesh (EasyTier) interface is trusted anyway.
  iptables -C FORWARD -i "$MESH_IF" -o "$VETH_HOST" -j ACCEPT 2>/dev/null || \
  iptables -A FORWARD -i "$MESH_IF" -o "$VETH_HOST" -j ACCEPT
else
  echo "WARNING: $MESH_IF not up yet; re-run $0 after the mesh is online" >&2
fi

mkdir -p /run/sshd
echo "$NETNS ready: ns=$NS_IP host=$HOST_IP ssh via $MESH_ADDR:$NS_SSH_PORT"
