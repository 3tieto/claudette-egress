# claudette-egress：零成本把 Claude 的出口换成美国住宅

> **免费**是这套方案的第一原则：住宅出口来自 [URnetwork](https://ur.io) 免费档的志愿者家宽，
> 组网用开源的 [EasyTier](https://github.com/EasyTier/EasyTier)（免注册），代理内核是开源的
> [sing-box](https://github.com/SagerNet/sing-box)，客户端是开源的 [claudette](https://github.com/oshinop/claudette)。
> **不需要买 VPS、不需要买住宅代理、不需要注册任何组网平台。**

## 效果预览

在 claudette 托管浏览器里打开 [ipqc.cc/claude](https://ipqc.cc/claude) 的 Claude 出口体检：
**100 分 · 环境自然**（美国运营商网段出口、双 ISP 已核实、4/4 域名可达、IP 纯净度 96、
核心域名出口一致、本机无泄露）。

![IPQC Claude 出口体检 100 分](https://i-01.eu.org/55015412-d88a-48a3-ab3b-55b3b208e2b5.avif)

> 截图来源 <https://ipqc.cc/claude>（第三方只读诊断工具，与 Anthropic 无关联；分数只反映当前
> 网络与浏览器环境层面，不代表账号层结果）。

---

## 摘要

注册/登录 Claude 时，出口 IP 的网络类型比“是不是美国”更重要：机房段即使国家正确，也更容易
触发验证与风控；而真正能过风控的是**家宽运营商出口**。

本项目的做法是：把 claude 和 claudette 的托管浏览器放进远端机器上一个**隔离的 network namespace**，
让这个 namespace 的 `claude` 进程与 `sshd` 转发的浏览器流量**一律经免费的 URnetwork 志愿者家宽出口**出网；
宿主机的组网、sshd 与默认路由完全不动，出任何问题都不会把机器锁死。
再配一个每 5 分钟巡检的 **janitor**，自动回收已死的 FUSE 挂载和会话残留，避免 `ls` 被死挂载卡死。

---

## 1. 项目背景

claudette 让 Claude Code 跑在远端机器上，同时把**本地文件**通过 sshfs 挂到远端、把**浏览器**
通过 `ssh -D` 的 SOCKS5 隧道借道远端出网（见 [viahost](https://github.com/oshinop/viahost)）。这带来两个现象：

1. **浏览器出口 = 远端机器的出口**：`ssh -D` 的连接由远端的 `sshd` 进程发起，浏览器看起来就站在远端那台机器上。
2. **Claude 自身流量 = 远端机器的出口**：bwrap 沙箱里的 `claude` 进程直接连 Anthropic API。

如果远端是机房 IP，那么“注册 Claude”这个动作就会同时暴露在机房段风控下。要改变它，
就必须让**这两股流量**都从住宅出口出去，而且不能把管理通道（ssh / mesh 组网）一起带下水。

---

## 2. 设计目标

| 目标 | 做法 | 成本 |
|---|---|---|
| 出口必须是**真住宅** | URnetwork 免费档志愿者家宽，四门信誉交叉筛选 | 0 |
| **免费且免注册**的组网 | EasyTier（自建 `network_name` + `network_secret`） | 0 |
| 不锁死管理通道 | 独立 netns，宿主路由/sshd/mesh 完全不动 | 0 |
| 可验证 | `verify.sh` + [ipqc.cc/claude](https://ipqc.cc/claude) 双端核对 | 0 |
| 自愈 | systemd user unit + 5 分钟 janitor | 0 |

---

## 3. 架构

```mermaid
flowchart TB
  subgraph LAPTOP["笔记本"]
    CL["claudette / claude 会话"]
    BR["托管浏览器 Camoufox"]
  end

  subgraph NODE["远端节点（美国机房或任意可 ssh 的机器）"]
    direction TB
    SSHD["宿主 sshd :22<br/>管理通道（不受影响）"]
    ET["EasyTier mesh 接口 et0<br/>免注册组网"]
    subgraph NS["隔离命名空间 claude-ns（唯一走住宅的地方）"]
      DNAT["宿主 DNAT：mesh地址:2222 → 10.200.0.2:22"]
      SSHD2["ns 内 sshd :22"]
      CLAUDE["claude（bwrap 沙箱）"]
      SB["sing-box TUN 172.19.0.1/30<br/>final = 住宅代理，DoH 也走它"]
    end
  end

  subgraph FREE["免费住宅出口层"]
    URN["URnetwork 免费档<br/>HTTPS 代理（子域名令牌）"]
    EXIT["美国真家宽出口<br/>CenturyLink · 双 ISP 已核实"]
  end

  CL -->|"ssh claude-us<br/>mesh地址:2222"| DNAT
  BR -->|"ssh -D SOCKS5"| DNAT
  DNAT --> SSHD2
  SSHD2 --> CLAUDE
  SSHD2 -->|"浏览器转发连接"| SB
  CLAUDE -->|"API / OAuth"| SB
  SB -->|"HTTPS CONNECT"| URN
  URN --> EXIT

  CL -.->|"日常管理"| ET
  ET --> SSHD
```

**为什么用 netns 而不是全机代理？** 全机 TUN 一旦异常（被 kill、规则残留）会把管理 ssh / mesh
一起掐掉，机器直接失联。独立命名空间里只有 veth + sing-box + sshd：出错只影响住宅会话，
`ip netns del` 一秒回滚。详见 [docs/architecture.md](docs/architecture.md)。

---

## 4. 访问时序

```mermaid
sequenceDiagram
  participant U as 用户 / 浏览器
  participant C as claudette（笔记本）
  participant Q as 宿主 DNAT
  participant S as ns 内 sshd
  participant X as claude（沙箱）
  participant T as sing-box TUN
  participant P as URnetwork 免费住宅出口

  U->>C: n1c（=claudette）
  C->>Q: ssh claude-us:2222
  Q->>S: DNAT → 10.200.0.2:22
  S->>X: bwrap 内启动 claude
  X->>T: HTTPS api.anthropic.com
  T->>P: HTTP CONNECT（TLS 子域名令牌）
  P-->>X: 住宅 IP 出口
  U->>C: n1c +browser
  C->>S: ssh -D SOCKS5
  S->>T: 浏览器转发的目标连接
  T->>P: 同上
  P-->>U: ipqc.cc/claude = 100 分
```

---

## 5. 住宅出口怎么找（同样全部免费）

```mermaid
flowchart LR
  A["枚举候选<br/>按城市 find-providers2"] --> B{"四门信誉"}
  B -->|"ip-api: hosting/proxy"| B1["淘汰机房"]
  B -->|"Scamalytics 欺诈分"| B2["≤10"]
  B -->|"IPPure 实测"| B3["fraudScore ≤10<br/>且 isResidential=true"]
  B1 --> X["丢弃"]
  B2 --> C["3 次 + 间隔 180s 再 3 次<br/>同 IP 才绑定"]
  B3 --> C
  C --> D["25MB 测速 + 绑定<br/>写 exit-winner.conf"]
  D --> E["sing-box 配置<br/>make-singbox-config.py"]
```

关键经验：**ip-api 的 `hosting=false` 会被骗**。实测里两个候选 ip-api 说不是机房、Scamalytics
0 分，但 IPPure 给出 `isResidential=false`（欺诈 42 / 88）且 rDNS 是 VPS 客户段；
只有同时满足 IPPure `isResidential=true` 且低分的家宽运营商出口才保留。
完整流程见 [docs/hunting-residential-exit.md](docs/hunting-residential-exit.md)。

---

## 6. 一步步配置

> 两个仓库：本仓库（公开，脚本/文档）与同名后缀 `.conf` 的**私有配置仓库**（IP、令牌、ssh 别名）。
> 第一步先确认手里有私有 conf：`egress.conf` / `exit-winner.conf` / `ur-credentials.conf`。

### 第 1 步：准备节点与组网

远端节点可以是任意能 ssh 的美国机器。用 EasyTier 免注册组网（双向 ssh）：

- 安装 EasyTier，写 `/etc/easytier/config.toml`（`network_name` + `network_secret` + 一个可达 peer）；
- 防火墙放行 `11010/tcp+udp`、`11012/udp`；
- 两端各加一条 ssh 配置即可互相 ssh。详见 [docs/easytier-mesh.md](docs/easytier-mesh.md)。

### 第 2 步：部署脚本与私有配置

```sh
git clone https://github.com/3tieto/claudette-egress /opt/claudette-proxy
git clone <私有 conf 仓库> /opt/claudette-proxy/conf-repo
mkdir -p /opt/claudette-proxy/conf
cp /opt/claudette-proxy/conf-repo/conf/*.conf /opt/claudette-proxy/conf/
chmod 600 /opt/claudette-proxy/conf/*.conf
```

### 第 3 步：装 sing-box 并生成配置

```sh
mkdir -p /opt/claudette-proxy/bin    # 放官方 sing-box 二进制
python3 /opt/claudette-proxy/make-singbox-config.py
```

生成器从 `conf/exit-winner.conf` 读取出口信息，输出 `sing-box.json`：TUN + `auto_route`，
`final = ur`（HTTPS 住宅代理），内网段走 direct，DNS 用 `ipv4_only` 经出口做 DoH。

### 第 4 步：起服务（systemd user unit，开机自启）

```sh
cp /opt/claudette-proxy/units/*.service /opt/claudette-proxy/units/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now claude-egress-netns claude-egress-singbox claude-egress-sshd claude-egress-janitor.timer
loginctl enable-linger root
```

四个服务：`netns`（veth/DNAT/NAT）、`singbox`（TUN）、`sshd`（ns 内 22）、`janitor`（5 分钟清理）。

### 第 5 步：配置笔记本侧

`~/.ssh/config`（或 `~/.ssh/ssh/` 下的独立文件）：

```
Host claude-us
  HostName <mesh 地址>
  Port <2222>
  User <user>
  IdentityFile ~/.ssh/<key>
  IdentitiesOnly yes
```

`~/.config/claudette/config.toml`：

```toml
host = "claude-us"
browser = "managed"
```

### 第 6 步：验证

```sh
claude +doctor                        # 笔记本侧：ssh/远端/浏览器 全绿
/opt/claudette-proxy/verify.sh        # 节点侧：ns 出口 = 住宅 IP，宿主出口未变
```

会话里 `curl -s https://api.ipify.org` 应等于私有 conf 的 `EXIT_IP`；
浏览器打开 <https://ipqc.cc/claude> 应看到 100 分（见图）。

### 第 7 步：日常使用

```sh
claude                     # 出口 = 住宅
claude +browser <url>      # 托管浏览器，同出口
```

切回普通线路：`CLAUDETTE_HOST=<原别名> claude`。

---

## 7. 自愈与死挂载清理

**症状**：`ls` 卡死、Ctrl-C 无效、一堆 `D` 状态进程。

**根因（读 claudette 源码）**：远端挂载是 `claudette __helper sftp | sshfs -f ... <mnt>`；
claude 退出后 helper 本该退出、sshfs 读 EOF 退出、watchdog 惰性卸载。故障时 sshfs 仍活着但请求无人应答，
挂载点留在 `/proc/mounts`，`ls --color` 一 stat 就卡在 `fuse_do_getattr`。

```mermaid
flowchart LR
  J["janitor.py 每 5 分钟"] --> F{"fuse.sshfs 挂载点"}
  F -->|"无 sshfs 进程"| D["判死"]
  F -->|"stdio 管道无对端"| D
  F -->|"FUSE waiting>0 持续≥60s"| D
  D --> A["写 abort 释放 D 进程"]
  A --> M["fusermount -u -z 惰性卸载"]
  M --> K["清理残留 sshfs/helper"]
  J --> G["清理无进程引用的 /tmp/claudette-* 与空挂载点"]
  J --> H["兜底清掉 sing-box 误写到宿主链路的 DNS"]
```

**永远不 stat 挂载点**，所以 janitor 自己不会踩坑。详见 [docs/janitor.md](docs/janitor.md)。

踩过的另外两个坑（已修）：

- 命名空间内 glibc 的 `nss-resolve` 会卡 127.0.0.53 → `ns-exec.sh` bind 专用 `nsswitch.conf`；
- sing-box 经 systemd-resolved 的 D-Bus 按 ifindex 设置链路 DNS，而 ifindex 是 per-netns 的，
  会误伤宿主链路 → `fix-host-dns.sh` 挂在 sing-box 的 `ExecStartPost`，janitor 再兜底。

---

## 8. 实测

| 项目 | 结果 |
|---|---|
| 出口类型 | 美国运营商网段，双 ISP 已核实 |
| IPQC Claude 环境分 | **100 / 100（环境自然）** |
| IP 纯净度 | 96 · 极度纯净 |
| 核心域名连通 | 4 / 4 |
| 网页与终端出口一致 | 一致，无跨界泄露 |
| 稳定性 | 绑定后 3 次 + 间隔 180s 再 3 次，同 IP |
| 成本 | **0 元** |

---

## 9. 局限

- 志愿者家宽会掉线；掉了按第 6 步/文档重跑筛选流程（脚本会先清旧出口再绑新出口）。
- 分数只反映当前网络与浏览器环境；注册仍可能触发手机验证或账号层风控，这不是网络配置能保证的。
- 请只用于你自己的账号、设备与网络，遵守目标服务的条款。

---

## 10. 参考

- claudette：<https://github.com/oshinop/claudette>
- viahost（浏览器隧道实现）：<https://github.com/oshinop/viahost>
- 住宅出口方法论与筛选脚本：<https://github.com/Jonnyhlkw/free-home-line>
- URnetwork：<https://ur.io> ｜ 接口 <https://api.bringyour.com>
- sing-box：<https://github.com/SagerNet/sing-box>
- EasyTier：<https://github.com/EasyTier/EasyTier>
- IP 体检：<https://ipqc.cc/claude>
- 信誉查询：<http://ip-api.com> ｜ <https://www.ip2location.io> ｜ <https://scamalytics.com> ｜ <https://my.ippure.com>
- 详细文档：[架构](docs/architecture.md) · [出口筛选](docs/hunting-residential-exit.md) ·
  [操作手册](docs/operations.md) · [EasyTier 组网](docs/easytier-mesh.md) · [janitor](docs/janitor.md)
