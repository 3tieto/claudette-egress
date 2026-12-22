# 操作手册

## 部署（远端节点）

```sh
# 代码 + 私有 conf
git clone <public-repo-url> /opt/claudette-proxy
git clone <private-conf-repo-url> /opt/claudette-proxy/conf-repo      # 私有
mkdir -p /opt/claudette-proxy/conf
cp /opt/claudette-proxy/conf-repo/conf/*.conf /opt/claudette-proxy/conf/
chmod 600 /opt/claudette-proxy/conf/*.conf
# sing-box 二进制
mkdir -p /opt/claudette-proxy/bin
curl -sL https://github.com/SagerNet/sing-box/releases/latest/download/<sing-box-linux-<arch>.tar.gz> | tar -xz -C /opt/claudette-proxy/bin
# 生成配置 + 起服务
/opt/claudette-proxy/make-singbox-config.py
cp /opt/claudette-proxy/units/*.service /opt/claudette-proxy/units/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now claude-egress-netns claude-egress-singbox claude-egress-sshd claude-egress-janitor.timer
loginctl enable-linger root           # 开机即起（root 的 user manager）
```

> NixOS 的 `/etc/systemd/system` 是指向 nix store 的只读链接，所以用 **user unit + linger**。
> 普通发行版直接放 `/etc/systemd/system`（`WantedBy=multi-user.target`）即可。

## 笔记本侧

`~/.ssh/config`（或 `~/.ssh/ssh/<name>` 之类的 include 目录）：

```
Host claude-us
  HostName <MESH_IP>      # 远端在 mesh 里的地址
  Port <PORT>             # 见 conf/egress.conf 的 NS_SSH_PORT
  User <user>
  IdentityFile ~/.ssh/<key>
  IdentitiesOnly yes
```

claudette 配置（`~/.config/claudette/config.toml`）：

```toml
host = "claude-us"
browser = "managed"
```

使用：

```sh
claude                      # 远端 claude 在 ns 里跑，出口 = 住宅 IP
claude +browser <url>       # 托管浏览器（Camoufox）走 ssh -D，出口同样是住宅 IP
claude +doctor              # 检查 ssh/远端/浏览器
```

- 想切回普通机房路径：把 `host` 改回原来的别名，或 `CLAUDETTE_HOST=<原名> claude`。
- 会话内验证出口：让 claude 跑 `curl -s https://api.ipify.org`，应等于 `conf/exit-winner.conf` 的 `EXIT_IP`。
- 浏览器时区/语言由 viahost `persona::locate` 按出口自动对齐；WebRTC `proxy_only`，不漏真实 IP。

## 巡检 / 换线 / 回滚

```sh
/opt/claudette-proxy/verify.sh          # 出口 IP、ip-api 归属、ns sshd、宿主出口
tail -20 /opt/claudette-proxy/janitor.log
# 换线（志愿者掉线时）
python3 /opt/claudette-proxy/free-home-line/screen.py enum      # 可跳过
python3 /opt/claudette-proxy/free-home-line/screen.py screen
python3 /opt/claudette-proxy/ippure-check.py
python3 /opt/claudette-proxy/finalize-winner.py
python3 /opt/claudette-proxy/make-singbox-config.py
systemctl --user restart claude-egress-singbox
# 回滚
systemctl --user stop claude-egress-sshd claude-egress-singbox claude-egress-netns
ip netns exec <ns> ip link set lo down 2>/dev/null; ip netns del <ns>
```

## 常见故障

| 现象 | 原因/处理 |
|---|---|
| 宿主 `Resolving timed out`，git/github 拉不动 | sing-box 误写宿主链路 DNS（见 architecture 坑 3）：`fix-host-dns.sh` 已挂在 sing-box `ExecStartPost`，也可 `systemctl restart systemd-resolved` |
| ns 内 DNS 超时 | `nsswitch.conf` 未被 bind（sshd 必须用 `ns-exec.sh` 启动） |
| ns 首次解析要 ~5s，之后 0.1s | DoH 经住宅代理建链（正常） |
| 改完 sshd 后第一次连还是旧行为 | 笔记本 ssh ControlMaster 复用了旧连接：`ssh -o ControlMaster=no -o ControlPath=none claude-us ...` 或重启 master |
| ns 出口变成机房 IP | `EXIT_*` 出口掉线/被删：重跑换线流程 |
| `ls` 卡死 | janitor 未生效或挂载不在受管前缀下，见 docs/janitor.md |
