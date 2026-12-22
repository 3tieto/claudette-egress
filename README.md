# claudette-egress

让 **claudette 会话里的 claude 以及 claudette 托管浏览器（Camoufox）** 从 **美国真家宽出口** 上网，
用于注册/登录类对 IP 纯净度敏感的操作。宿主网络、组网（EasyTier）、22 端口 sshd 完全不动，
所有住宅流量隔离在一个 network namespace 里。

配套的私有配置仓库同名、后缀 `.conf`（`claudette-egress.conf`）：**所有 IP、主机名、令牌、ssh 别名
都在那里**，本仓库不放任何地址或用户名。

## 架构

```
笔记本                         远端节点 (netns: claude-ns)                  住宅出口
claudette ──ssh <MESH_IP>:<PORT>──▶ sshd :22 ──┐
   │                            └─ claude (bwrap)  ──┼─▶ sing-box TUN ─▶ URnetwork HTTPS 代理 ─▶ <EXIT_IP>
   └─ 托管浏览器 ──ssh -D──────▶ 同一个 sshd 转发 ───┘        (final=ur, DoH 也经出口)
```

细节见 [docs/architecture.md](docs/architecture.md)。

## 快速开始

```sh
# 1) 私有 conf（含 IP/令牌/ssh 别名），别放进公开位置
git clone git@github.com:<USER>/claudette-egress.conf /opt/claudette-proxy/conf-repo
git clone git@github.com:<USER>/claudette-egress /opt/claudette-proxy
cp /opt/claudette-proxy/conf-repo/conf/*.conf /opt/claudette-proxy/conf/ && chmod 600 /opt/claudette-proxy/conf/*.conf
# 2) sing-box 配置 + 命名空间 + 服务
/opt/claudette-proxy/make-singbox-config.py
systemctl --user enable --now claude-egress-netns claude-egress-singbox claude-egress-sshd claude-egress-janitor.timer
# 3) 自检
/opt/claudette-proxy/verify.sh
```

## 目录

| 路径 | 说明 |
|---|---|
| `scripts/setup-ns.sh` | 建 veth/netns/DNAT/NAT/ip rule（读 `conf/egress.conf`） |
| `scripts/ns-exec.sh` | 进 netns 并带上 `nsswitch.conf`（跳过 nss-resolve，避免 glibc 卡 127.0.0.53） |
| `scripts/make-singbox-config.py` | 由 `conf/exit-winner.conf` 生成 sing-box 配置 |
| `scripts/verify.sh` | 出口 IP / ip-api 归属 / sshd / 宿主是否正常 |
| `scripts/fix-host-dns.sh` | 清掉 sing-box 误写到宿主链路 DNS（见 docs/architecture.md 坑） |
| `scripts/janitor.py` | 定时清理死掉的 sshfs 挂载/会话产物（避免 `ls` 卡死），见 docs/janitor.md |
| `scripts/ippure-check.py` | 对通过筛选的候选实测 IPPure 住宅性/欺诈分 |
| `scripts/finalize-winner.py` | 绑定最优出口，3+3 稳定性 + 25MB 测速 |
| `units/` | systemd user unit / timer |
| `examples/*.example.conf` | 私有 conf 的模板（占位符） |

## 相关链接

- claudette: <https://github.com/oshinop/claudette>
- viahost（浏览器隧道）: <https://github.com/oshinop/viahost>
- 住宅出口方法论与筛选脚本: <https://github.com/Jonnyhlkw/free-home-line>
- URnetwork: <https://ur.io> ｜ 接口 `https://api.bringyour.com`
- sing-box: <https://github.com/SagerNet/sing-box>
- EasyTier（免注册组网）: <https://github.com/EasyTier/EasyTier>
- 信誉查询: <http://ip-api.com> ｜ <https://www.ip2location.io> ｜ <https://scamalytics.com> ｜ <https://my.ippure.com>

## 注意

- 住宅出口是志愿者家宽，会掉线；掉线后重跑筛选流程，见 docs/operations.md。
- 出口只解决“看起来是美国住宅 IP”。注册仍可能触发手机校验/风控，这是对方策略。
- 本文方法仅用于你自己的账号、设备与网络。
