# claudette-egress：用便宜的美国 VPS 加免费住宅出口跑 Claude

做这件事需要一个能 ssh 的远端机器，通常就是一台美国 VPS。我这台是 netcup 的 ARM 机器，
价格很低，跑 claude 足够了。真正花钱的只有这台 VPS；住宅出口用 URnetwork 免费档，
组网用 EasyTier，代理内核用 sing-box，客户端用 claudette，这几样都不需要付费，
也不用另外买住宅代理或 VPN 订阅。

## 效果

在 claudette 的托管浏览器里打开 ipqc.cc/claude 做一次出口体检，结果是 100 分，
显示“环境自然”：美国运营商网段出口，双 ISP 已核实，四个核心域名都能通，
IP 纯净度 96，网页和终端出口一致，没有检测到泄露。

![IPQC Claude 出口体检 100 分](https://i-01.eu.org/55015412-d88a-48a3-ab3b-55b3b208e2b5.avif)

截图来自 https://ipqc.cc/claude 。它是第三方的只读诊断工具，和 Anthropic 没有关系，
分数只说明当前网络和浏览器这一层的情况。

## 要做的事

claudette 把 Claude Code 放在远端机器跑，本地的文件通过 sshfs 挂过去，
本地的浏览器则通过 `ssh -D` 的 SOCKS5 隧道借远端机器出网，实现细节在 viahost 里。
这样有两个结果：浏览器看起来站在远端机器那个位置，Claude 自己的 API 请求也从远端发出。

如果远端是机房 IP，注册 Claude 时就同时撞在机房段的风控上。要改掉这件事，
得让 claude 进程和 sshd 转发的浏览器流量都从住宅出口走，同时不能碰管理用的 ssh 和组网，
否则一次误操作就能把机器锁在外面。

## 思路

远端新建一个独立的 network namespace，把需要走住宅的东西全放进去：一个 veth 对、
一个 sing-box 的 TUN、一个只在这个 namespace 内监听的 sshd。宿主机只加几条 DNAT 和 NAT 规则，
把 mesh 地址上的一个端口转到 namespace 里的 22。宿主自己的 sshd、组网接口和默认路由都不变。

这样做的好处是失败范围小。sing-box 挂了、规则残留了，影响的只是住宅会话，
`ip netns del` 就能回滚，管理通道照旧。

## 架构

```mermaid
flowchart TB
  subgraph LAPTOP["笔记本"]
    CL["claudette 会话"]
    BR["托管浏览器 Camoufox"]
  end

  subgraph NODE["美国 VPS"]
    SSHD["宿主 sshd :22"]
    ET["EasyTier 接口 et0"]
    subgraph NS["命名空间 claude-ns"]
      DNAT["宿主 DNAT：mesh 地址:2222 → 10.200.0.2:22"]
      SSHD2["namespace 内 sshd :22"]
      CLAUDE["claude 进程（bwrap 沙箱）"]
      SB["sing-box TUN 172.19.0.1/30"]
    end
  end

  subgraph FREE["免费住宅出口"]
    URN["URnetwork 免费档 HTTPS 代理"]
    EXIT["美国运营商家宽出口"]
  end

  CL -->|"ssh claude-us:2222"| DNAT
  BR -->|"ssh -D SOCKS5"| DNAT
  DNAT --> SSHD2
  SSHD2 --> CLAUDE
  SSHD2 -->|"浏览器转发的连接"| SB
  CLAUDE -->|"API / OAuth"| SB
  SB -->|"HTTPS CONNECT"| URN
  URN --> EXIT

  CL -.->|"日常管理"| ET
  ET --> SSHD
```

## 一次会话里流量怎么走

```mermaid
sequenceDiagram
  participant U as 用户和浏览器
  participant C as claudette
  participant Q as 宿主 DNAT
  participant S as namespace 内 sshd
  participant X as claude
  participant T as sing-box TUN
  participant P as URnetwork 住宅出口

  U->>C: 运行 n1c
  C->>Q: ssh claude-us:2222
  Q->>S: DNAT 到 10.200.0.2:22
  S->>X: 在 bwrap 里启动 claude
  X->>T: 访问 api.anthropic.com
  T->>P: HTTP CONNECT
  P-->>X: 从住宅 IP 出去
  U->>C: 运行 n1c +browser
  C->>S: ssh -D 建立 SOCKS5
  S->>T: 转发浏览器的目标连接
  T->>P: 同上
  P-->>U: 打开 ipqc 显示 100 分
```

## 找住宅出口

URnetwork 免费档的出口来自志愿者家宽，一个账号同时只有一条活出口。筛选的流程是：
按城市枚举候选，逐个过几道信誉检查，过关的再做稳定性复测和测速，最后绑死一条。

```mermaid
flowchart LR
  A["按城市枚举候选"] --> B{"信誉检查"}
  B -->|"ip-api 的 hosting 和 proxy"| B1["机房段，丢弃"]
  B -->|"Scamalytics 欺诈分"| B2["要求 10 分以内"]
  B -->|"IPPure 实测"| B3["要求低分且 isResidential 为真"]
  B1 --> X["跳过"]
  B2 --> C["三次复测，隔 180 秒再测三次"]
  B3 --> C
  C --> D["25MB 测速后绑定，写进 exit-winner.conf"]
  D --> E["用脚本生成 sing-box 配置"]
```

有个坑值得写出来：ip-api 说 hosting 为 false 不等于这个 IP 真干净。实测里有两个候选
ip-api 判不是机房，Scamalytics 也是 0 分，但 IPPure 的 isResidential 是 false，
欺诈分 42 和 88，反解域名还是 VPS 客户段。真正留下来的是运营商家宽出口。

筛选和绑定的脚本都在 scripts 目录，流程细节写在 docs/hunting-residential-exit.md。

## 一步步配置

下面按顺序做完就行，每一步都可以单独验证。

### 第 1 步 准备 VPS 和组网

VPS 要能被你 ssh 到，系统随意。组网用 EasyTier，它不需要注册，两边写同一个网络名和密钥就行。
配置文件放 `/etc/easytier/config.toml`，防火墙放行 11010 的 tcp 和 udp，以及 11012 的 udp。
两端各加一条 ssh 别名，服务器和本机就能互相 ssh 了。细节在 docs/easytier-mesh.md。

### 第 2 步 放代码和私有配置

公开仓库放脚本和文档，私有仓库放 IP、令牌和 ssh 别名。

```sh
git clone https://github.com/3tieto/claudette-egress /opt/claudette-proxy
git clone <私有 conf 仓库> /opt/claudette-proxy/conf-repo
mkdir -p /opt/claudette-proxy/conf
cp /opt/claudette-proxy/conf-repo/conf/*.conf /opt/claudette-proxy/conf/
chmod 600 /opt/claudette-proxy/conf/*.conf
```

### 第 3 步 装 sing-box 并生成配置

把 sing-box 的官方二进制放到 `/opt/claudette-proxy/bin`，然后跑一次生成脚本。

```sh
python3 /opt/claudette-proxy/make-singbox-config.py
```

脚本读 `conf/exit-winner.conf` 里的出口信息，生成 `sing-box.json`。配置里 TUN 开了
auto_route，默认出站是住宅代理，内网网段直接走，DNS 只解析 IPv4 并且也经出口做 DoH。

### 第 4 步 起服务

四个服务都用 root 的 systemd user unit，加上 linger 就能开机自启。

```sh
cp /opt/claudette-proxy/units/*.service /opt/claudette-proxy/units/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now claude-egress-netns claude-egress-singbox claude-egress-sshd claude-egress-janitor.timer
loginctl enable-linger root
```

它们分别是：建命名空间和转发规则的 oneshot，跑 sing-box 的，跑 namespace 内 sshd 的，
以及每五分钟清理一次的定时器。

### 第 5 步 配置笔记本

在 `~/.ssh/config` 或者 `~/.ssh/ssh/` 下的单独文件里加一个别名。

```
Host claude-us
  HostName <mesh 地址>
  Port <2222>
  User <用户名>
  IdentityFile ~/.ssh/<密钥>
  IdentitiesOnly yes
```

再改 `~/.config/claudette/config.toml`。

```toml
host = "claude-us"
browser = "managed"
```

### 第 6 步 验证

```sh
claude +doctor
/opt/claudette-proxy/verify.sh
```

第一句在笔记本上跑，检查 ssh、远端和浏览器是否都正常。第二句在 VPS 上跑，
看 namespace 的出口是否等于私有配置里的 EXIT_IP，宿主机自己的出口有没有变。
会话里执行 `curl -s https://api.ipify.org` 也能核对一次，浏览器打开 ipqc 那个页面就是图里的分数。

### 第 7 步 日常使用

```sh
claude
claude +browser https://claude.ai
```

想走回机房线路，把 host 改回原来的别名，或者用 `CLAUDETTE_HOST=<原别名> claude` 临时切换。

## 清理和自愈

之前的故障是 `ls` 卡死，按 Ctrl-C 也没用，ps 里一堆 D 状态进程。查下来是 claudette 挂的
sshfs 挂载点已经死了：claude 退出之后 helper 和 sshfs 还在，FUSE 请求没人应答，
`ls --color` 一 stat 挂载点就卡在 fuse_do_getattr 里。

所以写了个 janitor 定时器，五分钟看一次挂载点。判定用了三条，都不需要去 stat 挂载点本身：
没有 sshfs 进程的，stdio 管道没有对端进程的，FUSE 队列的 waiting 连续两次大于零的。
判死之后先写 abort 把卡住的进程放出来，再惰性卸载，最后清掉残留的 sshfs 和 helper。
顺手还会删掉没有进程引用的 /tmp/claudette-* 文件和空的挂载点目录。

```mermaid
flowchart LR
  J["janitor.py 每五分钟"] --> F{"fuse.sshfs 挂载点"}
  F -->|"没有 sshfs 进程"| D["判死"]
  F -->|"管道没有对端"| D
  F -->|"FUSE waiting 持续大于 0"| D
  D --> A["写 abort"]
  A --> M["惰性卸载"]
  M --> K["清掉残留进程"]
  J --> G["清理 /tmp 会话残留和空目录"]
  J --> H["兜底清理被写错的宿主 DNS"]
```

另外两个坑也修了。namespace 里 glibc 会去问 127.0.0.53，那里没人听，解析就卡住，
所以用一个包装脚本在 namespace 里换掉 nsswitch.conf。sing-box 还会经 systemd-resolved
的 D-Bus 按自己的 ifindex 设置链路 DNS，而 ifindex 在命名空间里是各自计数的，
会误伤宿主机某条链路，把宿主 DNS 弄坏，所以 sing-box 启动后跑一次清理脚本，janitor 再兜一次。

## 实测

出口是美国运营商网段，双 ISP 已核实。ipqc 的环境分 100，IP 纯净度 96，四个核心域名都通，
网页和终端出口一致。绑定之后做了三次复测，隔 180 秒再测三次，IP 没变。除了那台 netcup 的 VPS，
这套方案没有别的费用。

## 局限

志愿者家宽会掉线，掉了就按前面的流程重筛一遍，脚本会先清掉旧出口再绑新的。
分数只反映网络和浏览器这一层，注册时该要手机验证还是会要，账号层面的风控和网络配置无关。
这套东西请只用在你自己账号和你自己的网络上，并遵守目标服务的条款。

## 参考

claudette：https://github.com/oshinop/claudette

viahost：https://github.com/oshinop/viahost

住宅出口的方法论和筛选脚本：https://github.com/Jonnyhlkw/free-home-line

URnetwork：https://ur.io ，接口在 https://api.bringyour.com

sing-box：https://github.com/SagerNet/sing-box

EasyTier：https://github.com/EasyTier/EasyTier

IP 体检：https://ipqc.cc/claude

信誉查询：https://ip-api.com 、https://www.ip2location.io 、https://scamalytics.com 、https://my.ippure.com

详细文档：docs/architecture.md 、docs/hunting-residential-exit.md 、docs/operations.md 、
docs/easytier-mesh.md 、docs/janitor.md
