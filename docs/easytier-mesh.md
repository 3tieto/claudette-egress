# EasyTier 组网（免注册，取代 Tailscale）

EasyTier 是去中心化的 P2P mesh VPN：**不需要注册账号、不需要中心化控制面**，只要有
`network_name` + `network_secret` 就能把服务器、笔记本、手机拉进同一个 `10.x` 网段，
之后互相 ssh 就像同局域网。适合替代 Tailscale / ZeroTier 的常见需求
（“回家连服务器”、“在外 ssh 本机”、“内网服务只暴露给组网”）。

## 1. 安装

```sh
# 方式一：发行版包管理器 / nixpkgs
#   NixOS:  environment.systemPackages = [ pkgs.easytier ];
# 方式二：GitHub Releases 二进制（linux/mac/windows 都有）
curl -fsSL https://raw.githubusercontent.com/EasyTier/EasyTier/main/script/install.sh | sh
# 方式三：docker
docker run -d --name easytier --network host --cap-add NET_ADMIN \
  easytier/easytier:latest -c /etc/easytier/config.toml
```

客户端侧用 `easytier-cli peer` / `easytier-cli node` 看邻居和路由。

## 2. 配置文件

每台机器一份 `config.toml`（放 `/etc/easytier/config.toml`，权限 600）：

```toml
instance_name = "node-a"
hostname      = "node-a"
ipv4          = "10.88.0.10/16"     # 每台机器一个不冲突的地址，同一网段
dhcp          = false

listeners = [
  "tcp://0.0.0.0:11010",
  "udp://0.0.0.0:11010",
  "quic://0.0.0.0:11012",
]

[network_identity]
network_name   = "my-mesh"            # 相当于“网络名”，公开无所谓
network_secret = "<随机长串>"         # ← 真正的凭据，别进公开仓库

# 至少给一个可达的 peer 做引导；公网/有固定地址的机器当种子节点
[[peer]]
uri = "tcp://<seed-host>:11010"
[[peer]]
uri = "udp://<seed-host>:11010"
[[peer]]
uri = "quic://<seed-host>:11012"

[flags]
latency_first     = true
multi_thread      = true
enable_quic_proxy = true
enable_encryption = true
enable_ipv6       = true
dev_name          = "et0"            # 建出来的 TUN 网卡名
```

- 种子节点的 `listeners` 要能被别人连到；其它节点可以只做客户端（不写 listeners）。
- 有 NAT 的机器不写死 IP 也行，`dhcp = true` 让组网分配。
- 所有节点 `network_name` + `network_secret` 必须一致。

## 3. systemd（NixOS 示例）

```nix
services.easytier = {
  enable = true;
  configFile = "/etc/easytier/config.toml";   # 或直接写 settings
};
```

普通发行版：

```ini
# /etc/systemd/system/easytier.service
[Unit]
Description=EasyTier Mesh Daemon
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/easytier-core -c /etc/easytier/config.toml
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

## 4. 防火墙

组网本身只需要入站放行 EasyTier 的端口（三选一即可互通，建议 tcp/udp 都放）：

| 协议 | 端口 |
|---|---|
| tcp/udp | 11010 |
| quic(udp) | 11012 |

```sh
ufw allow 11010/tcp; ufw allow 11010/udp; ufw allow 11012/udp
# firewalld
firewall-cmd --permanent --add-port=11010/tcp --add-port=11010/udp --add-port=11012/udp && firewall-cmd --reload
# nftables / iptables：在 INPUT 里放行上述端口
```

**然后 sshd 保持监听 0.0.0.0:22（默认）即可**：
- 想限制只有组网能 ssh：防火墙只放行 `-i et0 -p tcp --dport 22`，公网 22 关掉；
- 想更省心：sshd 配置 `ListenAddress 0.0.0.0`，防火墙放行 et0 接口。

## 5. 双向 ssh：服务器 ↔ 本机

两端在同一个 mesh 后，双向都是普通 ssh，不需要反向隧道：

**服务器 ssh 本机**

1. 本机（macOS 注意“远程登录”/sshd 要开：`sudo systemsetup -setremotelogin on`；Linux 装 openssh-server）。
2. 本机 sshd 监听 0.0.0.0:22，防火墙放行 et0（或默认全放）。
3. 服务器的 `~/.ssh/config` 加：

```
Host mylaptop
  HostName 10.88.10.2          # 本机在 mesh 里的地址
  User <本地用户名>
  IdentityFile ~/.ssh/id_ed25519
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
```

   把服务器上的 `~/.ssh/id_ed25519.pub` 追加到本机 `~/.ssh/authorized_keys`。
   之后服务器上 `ssh mylaptop`、`scp`、`rsync` 都能用。

**本机 ssh 服务器**

```
Host myserver
  HostName 10.88.0.10
  User root
  IdentityFile ~/.ssh/id_ed25519
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
```

- 建议 `ServerAliveInterval 30` / `ServerAliveCountMax 3` 防止 NAT 空闲断链。
- `ProxyJump none`：走 mesh 直连，别再叠跳板。
- mac/Linux 的 ssh 端口占用冲突时，用 `ControlMaster no` / `ControlPath none` 排除复用旧连接。

## 6. 验证

```sh
easytier-cli peer            # 邻居是否在线、延迟
easytier-cli node            # 本机节点信息
ip -4 addr show et0          # mesh 地址
ssh myserver 'hostname; ip -4 addr show et0 | head -3'
ssh mylaptop 'hostname'      # 反向同样通
```

## 7. 注意

- `network_secret` 等于整个内网的口令：放私有 conf 仓库/密码管理器，别写进公开文档。
- EasyTier 默认走 P2P；两端都在 NAT 后时会经公共 relay，延迟/带宽受 relay 影响；有公网机器做
  seed 通常能打洞成功。
- 本项目的住宅出口 DNAT 依赖 mesh 接口名（`et0`）与本机 mesh 地址：见 `conf/egress.conf` 的
  `MESH_IF` / `MESH_ADDR`。改网段后同步改 conf。
- EasyTier 的 `dev_name` TUN 在 Linux 上需要 `CAP_NET_ADMIN`（root 或 `--cap-add NET_ADMIN`）。
