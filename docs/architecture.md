# 架构：为什么用 netns 而不是系统级代理

## 两个必须走住宅出口的流量面

1. **claude 进程本身**（bwrap 沙箱里）：API/OAuth 请求。
2. **claudette 托管浏览器**（Camoufox）：viahost 用 `ssh -D 127.0.0.1:<port> <host>` 在笔记本上开
   SOCKS5，浏览器流量经 ssh 隧道到远端，由远端 sshd 拨号；隧道里的 `-D` 转发连接是 **sshd 进程**
   发起的。所以浏览器出口 = 远端 sshd 所在网络。

因此光给 `claude` 设 `HTTPS_PROXY` 不够：ssh 转发不受进程环境变量控制，必须在 **网络层** 让
sshds 的拨号走住宅出口。

## 为什么不用全机 TUN / 全局路由

远端通常还有 EasyTier 之类的 mesh 组网（管理 ssh 走它）和物理网卡默认路由。全机 TUN 一旦
异常（sing-box 被 kill、规则残留）会连管理通道一起掐掉，直接把机器锁死。所以选择：

- 新建独立 **network namespace `claude-ns`**，里面只放：
  - `veth` 10.200.0.1/30 ↔ 10.200.0.2/30（默认路由经宿主机 NAT 出网）
  - `sing-box`：TUN 172.19.0.1/30 + auto_route，`final=ur`（URnetwork HTTPS 代理），
    内网段 `10/8 172.16/12 192.168/16` 走 direct（这样 ns 内 sshd 能回连笔记本）
  - 第二个 `sshd`（仅监听 ns 内 22，和宿主 22 端口互不冲突）
- 宿主机只做两件事：
  1. `DNAT <MESH_IP>:<PORT> → 10.200.0.2:22`
     - `PREROUTING`：mesh 上的包（L3 转发）
     - `OUTPUT`：本机 EasyTier 会自己拨号（本地产生连接），必须也 DNAT
  2. `MASQUERADE 10.200.0.0/30` + `FORWARD`（含 `-i <MESH_IF> -o veth` 的 NEW 放行，因为 DNAT 后
     连接在 FORWARD 里是 NEW）

出问题只影响 ns，删掉 ns 即回滚，宿主 22 端口/mesh 完全不受影响。

## 三个踩过的坑

### 1. ns 内 DNS 卡 5 秒然后失败

NixOS/多数发行版 `nsswitch.conf`：`hosts: mymachines resolve [!UNAVAIL=return] files myhostname dns`。
ns 里 127.0.0.53 的 systemd-resolved stub 不可达，glibc 在 `resolve` 模块上阻塞。
解决：`ns-exec.sh` 在 ns 的 mount namespace 里 bind 一份自己的 `nsswitch.conf`（`hosts: files dns`），
sshd 用 `ns-exec.sh` 启动，会话子进程继承。

### 2. DNS 泄漏 / DNS 走不通

- ns 的 `resolv.conf`（`ip netns exec` 自动 bind `/etc/netns/<ns>/resolv.conf`）写 `nameserver 1.1.1.1`。
- sing-box `auto_route` 默认加了 `ip rule not dport 53 lookup main`（DNS 绕过 TUN）。
  想要 DNS 也走住宅出口（sing-box hijack 后用 DoH 经 `ur` 出去）就再加一条更高优先级的规则：
  `ip rule add dport 53 lookup <sing-box 路由表> priority 8999`。
- DNS 配置 `strategy: ipv4_only`（TUN 只有 IPv4），并关闭 ns 内 IPv6，避免 AAAA 等待。

### 3. 把宿主 DNS 弄坏了（重要）

sing-box（1.14）会把 TUN 地址作为 DNS 通过 **systemd-resolved 的 D-Bus** 设置到「它的 ifindex」上。
**ifindex 是 per-netns 的**：ns 里的 ifindex 8 会被宿主 resolved 当成宿主的 8 号链路
（可能是 mesh 接口或 veth），于是宿主 DNS 被改成 TUN 对端地址、带 `~.` 默认域，
宿主解析全挂（表现为 `Resolving timed out`，连 github/git 都拉不动）。
解决：
- sing-box unit 加 `ExecStartPost=/opt/claudette-proxy/fix-host-dns.sh`，
  对 `<MESH_IF>`、`<VETH_HOST>` 执行 `resolvectl dns <link> ''` + `domain ''` + `default-route no`；
- janitor 每 5 分钟再兜一次（`HOSTDNS ... -> clearing`）；
- 宿主 DNS 恢复也可直接 `systemctl restart systemd-resolved`。

## 文件/服务

| 服务 | 作用 |
|---|---|
| `claude-egress-netns.service` | oneshot 跑 `setup-ns.sh` |
| `claude-egress-singbox.service` | `ip netns exec <ns> sing-box run -c sing-box.json` + 清宿主 DNS |
| `claude-egress-sshd.service` | `ns-exec.sh <ns> sshd -D -e -p 22` |
| `claude-egress-janitor.service` + `.timer` | 每 5 分钟清理死挂载/残留 + 宿主 DNS 兜底 |

放在 root 的 user manager（`~/.config/systemd/user`）+ `loginctl enable-linger root`，
在 `/etc/systemd/system` 只读（NixOS）的机器上也能开机自启；如果宿主是普通发行版，
把 unit 里的 `[Install] WantedBy=default.target` 改成 `multi-user.target` 放进 `/etc/systemd/system` 即可。
