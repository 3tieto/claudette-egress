# janitor：定时清理“死掉的东西”，避免 `ls` 卡死

## 症状

在某台跑 claudette 的机器上 `ls` 会卡死、Ctrl-C 无效，`ps` 里一堆 `D` 状态进程。
栈是 `fuse_do_getattr` → `request_wait_answer`：**stat 了一个已死的 FUSE 挂载点**。
`ls --color`（终端默认）要给每个条目判定类型，会对每个条目 stat；目录里有死挂载点就卡在 D。

## 为什么会有死挂载（读 claudette 源码）

claudette 远端把项目目录挂到本地路径：

```
claudette __helper sftp <sock> <warm>   |   sshfs -f -o ...,cache=no :/ <mnt>
```

- sshfs 通过 stdin/stdout 管道和 helper 说 SFTP；helper 又连着 claude 那侧。
- 正常：claude（bwrap 沙箱里）退出 → helper 退出 → sshfs 读到 EOF → claudette 的
  watchdog（`ended()`，见远端 wrapper shell）发现管道进程结束，`fusermount -u -z`。
- 故障：claude 进程变 zombie（`[.claude-wrapped] <defunct>`）、helper 和 sshfs 仍活着，
  sshfs 停在 futex，`/dev/fuse` 还在，挂载点在 `/proc/mounts` 里，但请求无人应答 → 永远挂起。

## 判定“死掉”的三种条件（都不需要 stat 挂载点）

对每个 `fuse.sshfs` 挂载点（只处理 claudette 的路径前缀 `/tmp/claudette-`、`~/.claudette/ws/`）：

1. **没有 sshfs 进程**（argv 里带该挂载点）→ 死。
2. **stdio 管道没有对端进程**（helper 已经没了：读 sshfs 的 fd0/fd1 `pipe:[inode]`，在
   `/proc/*/fd` 里找不到别的持有者）→ 死。
3. **FUSE 请求队列卡住**：`/sys/fs/fuse/connections/<minor>/waiting > 0` 连续两次（≥60s）→ 死
   （覆盖“helper 还活着但 claude 早没了”的那种僵尸态）。

## 处置

```sh
echo 1 > /sys/fs/fuse/connections/<minor>/abort   # 释放 D 状态进程（不写这个，D 进程要等卸载才醒）
fusermount3 -u -z <mnt>                            # 惰性卸载
kill -9 <sshfs pid>                               # 清掉残留 sshfs
kill -9 <helper peers>                            # 第 3 种情况顺手清掉管道对端 helper
```

另外还会清（`janitor.py`）：

- `/tmp/claudette-<id>*` 会话文件：**当前没有任何进程 cmdline 引用该 session id** 且文件超过 10 分钟
  → 删文件、空目录 `rmdir`。
- `~/.claudette/ws/*/*` 空挂载点目录：`rmdir`（只删空目录）。
- 宿主 DNS 兜底：如果 `<MESH_IF>`/`<VETH_HOST>` 上有 systemd-resolved 的 per-link DNS（sing-box
  误写，见 architecture 坑 3），清掉。

**永远不 stat 挂载点**，所以 janitor 自己不会踩坑。

## 定时运行

- `claude-egress-janitor.service`（oneshot）+ `claude-egress-janitor.timer`（`OnBootSec=2min`,
  `OnUnitActiveSec=5min`，root user manager + linger）。
- 手动：`python3 /opt/claudette-proxy/janitor.py`（加 `--dry-run` 只打印不改）。
- 日志：`/opt/claudette-proxy/janitor.log`（>200KB 自动截半）。
- 状态（stuck 计时）：`/run/claude-egress-janitor-state.json`。

## 为什么不是“看到 D 进程就 kill -9”

D 状态进程收不到信号；必须先把 FUSE 请求 abort/卸载，进程才会返回。所以 janitor 做的是
**先 abort + lazy umount，再清理 sshfs**。
