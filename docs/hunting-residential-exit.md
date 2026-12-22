# 怎么找一个高质量的美国住宅出口

方法论来自 [free-home-line](https://github.com/Jonnyhlkw/free-home-line)（URnetwork 免费档），
这里记录我们实际跑的顺序与判据。**机房 IP 再干净也不算数**：只看多站交叉后的住宅定性。

## 1. 账号

- URnetwork（ur.io）免费档：一个账号同时只有 1 条活出口；要几条线就几个账号。
- 注册后拿 `urn_...` API key（`https://api.bringyour.com/account/api-key`），放
  `conf/ur-credentials.conf`（600）。

## 2. 枚举候选（按城市，不要用国家质量桶）

```sh
python3 screen.py enum    # /account -> find-provider-locations -> find-providers2
```

- 质量桶会被机房出口占满，按城市枚举候选更多。
- 我们按 `tier` 排：**先 tier 22/3（更像志愿者家宽），再 tier 1**（tier 1 往往是 Akamai /
  Google Fiber 这类快但被风控当机房/ISP 的）。
- 一眼排除：`hosting=true`、ASN/org 命中云厂商关键词、rdns 是 `*.clients.<vps-host>` 这种。

## 3. 四门洁净判定（全过才算合格）

| 门 | 判定 |
|---|---|
| ip-api | `hosting=false` 且 `proxy=false` |
| IP2Location | `is_proxy=false`（免费 1000 次/天） |
| Scamalytics | 欺诈分 ≤ 10、无黑名单 |
| IPPure（实测） | `fraudScore ≤ 10`；**并且 `isResidential=true`** |

**实测里最容易被骗的一门就是 IPPure 的 `isResidential`**：
两个候选在 ip-api 上 `hosting=false`、Scamalytics 0 分，但 IPPure 给出
`isResidential=false` + 欺诈 42 / 88，rdns 是 `xx.clients.gthost.com` —— 本质是 VPS 机房。
所以 finalize 之前必须对入围者做 IPPure 实测（`ippure-check.py`），别只看 ip-api。

## 4. 绑定 + 稳定性

- 一个账号只有一条活出口：`/network/auth-client` 指定 `connect_location_id` 创建 pinned proxy。
- 绑完做 **3 次 + 间隔 180s 再 3 次** 出口 IP 复测（必须一致），再 25MB 下载测速
  （5MB 会因 TCP 慢启动被严重低估）。
- 志愿者家宽会掉线：掉了重新跑 `screen → ippure-check → finalize → make-singbox-config`。

## 5. 本次实测（示例）

| 候选类型 | ip-api hosting | Scamalytics | IPPure fraudScore | isResidential | 结论 |
|---|---|---|---|---|---|
| VPS 机房（rdns `*.clients.<host>`） | false | 0 | 42 | false | 淘汰 |
| VPS 机房 | false | 0 | 88 | false | 淘汰 |
| 家宽运营商（CenturyLink，WA/Seattle） | false | 5 | **1** | **true** | 绑定使用 |

绑定的出口：稳定 3+3 同 IP，延迟 ~470ms，下载 ~4.5Mbps（够注册/浏览）。

## 6. 工具

- `scripts/ippure-check.py`：对 screen 的 passers 逐个创建 pinned proxy → `my.ippure.com/v1/info`
  → 记录 `fraudScore` / `isResidential` / ASN。
- `scripts/finalize-winner.py`：挑 `isResidential && fraudScore` 最优者，绑定、稳定性复测、
  25MB 测速，写 `conf/exit-winner.conf`。
- `make-singbox-config.py`：把 `exit-winner.conf` 变成 sing-box 配置（HTTPS 代理用
  **子域名令牌** 形式：`server=<token 小写>.<edge host>`，`tls: true`，不写用户名密码）。
