# Prometheus 订单服务抓取告警实验

已知目标抓取失败用下方规则。若两台中消失一台也要告警，直接看[固定名单与真实抓取](#orders-coverage)。弹性伸缩看[动态名单](#dynamic-roster)，名单可能断更或少传实例时看[快照核验](#roster-snapshot)。

## 已知目标的抓取失败

上线告警前，用固定的指标样本检查等待时间、触发时刻、恢复和标签，避免一次短暂抓取失败就报警，或修改规则后无法发现行为变化。本节默认使用 Prometheus **3.16.0** 镜像内的真实 `promtool` 规则求值器；输入是测试样本，无需启动订单应用或等待真实的几分钟。

规则见 [alerts.yml](alerts.yml)：当 `up{job="orders"} == 0` 持续满足 `for: 2m`，触发 `OrdersTargetDown`。每个实例按自己的标签分别累计等待时间。`severity: page` 随告警输出，`summary` 引用实例标签，便于后续接入通知路由。

## 接入步骤

需要可运行 Linux 容器的 Docker，以及 Bash、Zsh 或 POSIX Shell。首次运行需要联网拉取 `prom/prometheus:v3.16.0`。从仓库根目录执行：

```bash
sh labs/prometheus-rules/verify.sh
```

脚本输出版本，用 `promtool check rules` 和 `promtool test rules` 检查四套规则与样本。实验目录以只读方式挂载，容器禁用网络且退出后自动删除，不占用服务端口。规则文件能通过语法检查，并不代表其触发行为符合预期，必须同时检查规则测试的结果。

接入已有 Prometheus 时，将规则文件放入配置目录，用 `rule_files` 加载，并确保抓取配置的 job 名称为 `orders`。以下片段需合并到自己的 `prometheus.yml`，规则路径相对于该配置文件：

```yaml
global:
  evaluation_interval: 1m
rule_files:
  - alerts.yml
```

本实验将采样间隔和求值间隔均设为 1 分钟，便于读时间线；实际告警延迟还受抓取和规则求值间隔影响。真实目标的抓取配置、配置检查和重新加载应按部署环境验证。

## 验证方法

[alerts.test.yml](alerts.test.yml) 中每组样本的第一项对应 `0m`，后续每项增加 1 分钟。例如 `1 0 0 0 1` 表示 `1m` 首次抓取失败，`3m` 才累计满两分钟，`4m` 恢复。

| 测试场景 | 样本 | 预期结果 |
| --- | --- | --- |
| 短暂故障 | `1 0 1 1 1` | 等待期间恢复，不产生 firing 告警 |
| 持续故障及恢复 | `1 0 0 0 1` | `2m` 为 pending，`3m` 为 firing，`4m` 解除 |
| 等待被恢复重置 | `1 0 1 0 0 0 1` | `2m` 恢复，`3m` 重新等待，`4m` 未触发，`5m` 才触发，`6m` 解除 |

持续故障场景还提供始终健康的第二个订单实例，以及另一个 job 的故障样本。断言只允许故障的订单实例触发，并核对标签和模板生成的注释，防止选择器或通知内容被误改。

`alert_rule_test` 检查 firing 告警；其期望为空不能证明存在 pending。实验另用 `promql_expr_test` 查询 `ALERTS{alertname="OrdersTargetDown"}`，断言结果包含 `alertstate="pending"`，并检查后续 firing 和恢复后的空结果。命令退出码应为 0，输出包含 `SUCCESS: 1 rules found` 和规则测试的 `SUCCESS`。

也可以将规则复制到临时目录，把 `for: 2m` 改成 `for: 1m` 再运行原测试。预期测试以非零退出，提前触发与原期望冲突；不要将这个故意改错的版本用于部署。

## 运行边界

`for` 要求同一标签集合在每次求值时持续满足条件，中途恢复会重新计时。本规则未设置 `keep_firing_for`，条件首次不满足时就解除。`up == 0` 检测的是已知抓取目标的失败，不能覆盖从服务发现中消失的目标；固定名单可用[下面的替代规则](#orders-coverage)。输入中的 `_` 和 `stale` 也不能当作 `up=0`。

以上只验证合成样本。下节单独验证真实抓取与文件发现。要验证通知送达，可另看[双实例通知分组实验](../alertmanager-webhook/README.md)。通知分组、抑制与静默见 [Alertmanager 手册](../../docs/components/observability-tools.md#alertmanager)。

## 官方资料

- [Prometheus 官方仓库](https://github.com/prometheus/prometheus)与 [3.16.0 发布记录](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)。
- [官方规则测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml)及[配套规则](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/rules.yml)，可对照 `ALERTS` 的 pending 检查。
- [规则单元测试格式](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)与 [`promtool` 命令](https://prometheus.io/docs/prometheus/latest/command-line/promtool/)。
- [告警规则、等待和恢复语义](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)、[配置与规则加载](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)、[官方 Docker 镜像用法](https://prometheus.io/docs/prometheus/latest/installation/)。

<a id="orders-coverage"></a>
## 一台消失，另一台还能抓到

[订单服务监控选型](../../docs/scenarios/order-service-monitoring.md)适用于需要区分抓取、就绪与通知的问题。固定双实例需要持续采集时，可用 [coverage.yml](coverage.yml) 替换该范围内的单纯失败告警。预期名单不能跟着发现文件一起删，否则丢失目标时就没有可比的基准。

### 如何判断

`label_replace` 给两个常量各加一个预期实例名。`unless on (instance)` 从中扣掉 `up{job="orders"} == 1` 的实例。右侧必须用过滤比较，写成 `== bool 1` 会保留值为 0 的序列，集合运算仍会把它扣掉。只查 `absent(up{job="orders"})` 则会因为 B 仍在而漏掉 A。

告警沿用预期侧的标签，抓取失败与序列消失共用同一计时。不要把变化的原因写进告警标签。用 `up` 排查原因，0 表示该次抓取失败，空结果也可能来自标签改名或监控刚启动。文件更新、抓取、旧样本失效、规则求值都需要时间，`for: 2m` 从首次求值命中算起。

### 复现与验收

校验 [3.16.0 官方发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)的 SHA-256，确保同一包里的两个命令可用。脚本使用 Python 3.11+ 标准库解析告警时间。在仓库根运行以下命令。

```sh
prometheus --version
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 labs/prometheus-rules/verify_coverage.py
```

- 规则检查可单独运行。`PROMTOOL` 接受命令名或绝对路径。两份规则各找到一条，两份测试均输出 `SUCCESS`。[新增测试](coverage.test.yml)用分钟样本覆盖缺失转失败、真实恢复重置、两台同时消失、其他任务同名实例和已退役实例。`_` 只跳过一个样本，查询仍可能读到旧值，`stale` 显式标记序列失效。
- [回环脚本](verify_coverage.py)的 `publish` 写入带稳定实例标签的 JSON，`prometheus` 加载配置，`exercise` 通过即时查询和告警 API 核对结果。脚本只加载新规则，使用动态回环端口、独立临时数据，抓取和求值每秒一次，保留完整两分钟等待。退出时关闭进程、端点并清理临时目录。若接入自己的服务，将模拟目标替换为实际指标地址，保留独立的预期配置和唯一 ID。

**2026-12-17 实测**　macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0 原生发行包。移除的是发现记录，A 的模拟指标端仍在运行。加回前令它返回 HTTP 503。`elapsed` 取首次 firing 样本的时间戳减去同一次告警的 `activeAt`，不包含从摘除目标到旧序列失效的等待。

```text
PASS both up=1 alerts=0
PASS A absent B=1 up_zero_series=0 pending=A
PASS A absent B=1 firing=A elapsed=119.999s
PASS A rejoined HTTP=503 up=0 B=1 firing=A same_activeAt
PASS A recovered B=1 alerts=0
```

这里的 119.999 秒来自两种时间精度。[告警求值](https://github.com/prometheus/prometheus/blob/v3.16.0/rules/alerting.go)按完整时间差判断是否满两分钟，写入样本时[只保留整毫秒](https://github.com/prometheus/prometheus/blob/v3.16.0/model/timestamp/timestamp.go)，而 [API](https://github.com/prometheus/prometheus/blob/v3.16.0/web/api/v1/api.go) 返回的开始时间可精确到亚毫秒。脚本允许这一精度差和一轮求值间隔。

另在临时副本分别把比较改为 `== bool 1`、等待缩至一分钟、去掉 job 限定，原测试均以非零退出。此次联调仅验证本地文件发现、抓取和告警状态。未运行真实订单应用、注册中心或通知接收方。

[官方集合运算](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [标签函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [过期样本](https://prometheus.io/docs/prometheus/latest/querying/basics/#staleness) · [告警查询 API](https://prometheus.io/docs/prometheus/latest/querying/api/#alerts)

<a id="dynamic-roster"></a>
## 动态预期名单：扩容缺口和正式缩容分开看

[接入方案](../../docs/scenarios/order-service-monitoring.md#dynamic-roster)。2026-12-17，OpenAI 托管 Debian 13 x86_64，官方 Linux/amd64 Prometheus 和 promtool 3.16.0，Python 3.12。发行包 SHA256 `68727009472a2c02e1ff7f062fd5b3e637285bffc8fc2d340c76fb449d6e0f34`，运行前核对。

先运行 `PROMTOOL=promtool sh labs/prometheus-rules/verify.sh` 检查四套规则和四份固定时钟样本。再运行 `python3 -B labs/prometheus-rules/verify_roster.py`。脚本维护独立 HTTP 名单并通过文件发现更改业务抓取目标。等待真实两分钟告警，检查 `up` 和 `/api/v1/alerts` 的标签、状态和 `activeAt`。

```text
PASS desired A,B,C discovery A,B: only C firing
PASS retire A before discovery catches up: no A alert; C retains activeAt
PASS C discovered with HTTP 503, then 200: only successful scrape clears C
PASS independent roster HTTP 503: dedicated unknown-coverage alert pending
PASS authoritative empty 200 is not the same as roster HTTP 503
```

名单故障持续两分钟的 firing 和整个名单目标消失由固定时钟样本覆盖；回环联调只等到该告警 pending，再恢复端点。名单故障时实例告警清除，必须用名单状态区分未知与恢复。未测试 Kubernetes 控制面、生产名单的新鲜度、部署和通知。

<a id="roster-snapshot"></a>
## HTTP 200 的空名单会不会已经过期？

**解决什么业务问题？** 缓存一直提供昨天的空名单时，抓取成功也可能漏报新扩的实例。**建议怎么使用？** 已有单一权威名单且担心中途断更或少传成员时，采用[带核验时间和条数的方案](../../docs/scenarios/order-service-monitoring.md#roster-snapshot)。先确定成员核验周期和最大允许延迟。若无法取得这两项凭据，不能直接把未知覆盖显示为健康。

### 接入

将 [roster-snapshot.yml](roster-snapshot.yml) 单独放入 `rule_files`，替换 `roster.yml`。一个环境只抓一个名单源，保持默认标签处理，不要沿用普通动态方案中的 `metric_relabel_configs`。业务抓取任务 `orders` 以 `instance` 区分目标。名单任务见[可运行配置](verify_snapshot.py)中的 `main`。下面是一个完整响应示意，时间值为示例 Unix 秒，接入时换成实际成功核验时刻。

```text
orders_roster_verified_timestamp_seconds 1767225600
orders_roster_expected_count 2
orders_expected_instance{order_instance="orders-a"} 1
orders_expected_instance{order_instance="orders-b"} 1
```

- 从控制面的同一已完成快照读应有数和成员。条数不能从收到的残片反算。并发发布时先完整构建再原子切换，并由发布方防止旧版本回写。失败就重试核验，保留原时间或返回错误。合法的零实例仍返回两项表头，条数为 0。
- 同组先计算成员行数，再计算 `orders:roster_snapshot_valid`。只有一条成功的名单 `up`、唯一核验时间与应有数、年龄落在闭区间 [0, 180] 秒、行数等于应有数且每个 ID 非空、唯一、值为 1 才通过。用 `time()` 减指标**值**，重抓缓存只会刷新样本时间。请按实际刷新周期、传输延迟和时钟偏差调整阈值。
- 有效时按 `order_instance` 对齐 `instance`，扣除抓取成功者。无效时停用逐实例判断，只保留一条名单告警。原因和时间不进告警标签，故障切换不会重置同一等待期。查询 `ALERTS{alertname=~"OrdersRoster.*"}` 与 `up{job="orders"}`，再看 `/api/v1/alerts` 的 `activeAt`。告警解除不保证接单成功。
- 过期和等待是两段时间。断更后可能要等约三分钟才判无效，再等两分钟才 firing，另计抓取和求值间隔。若不允许这段盲区，须缩短阈值、调整等待并单独验收。不要凭没有 firing 推断覆盖正常。

### 运行与核对

按上文准备同版原生命令及 Python 3.11+，在仓库根执行。脚本只用标准库，回环随机端口，独立临时目录，结束后关闭服务并删除临时数据。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_snapshot.py
```

[固定时钟样本](roster-snapshot.test.yml)检查核验后第 180 秒仍有效，181 秒进入 pending，301 秒 firing，302 秒收到新空表解除。另验来源缺失、两源混入、重复 ID、成员值错误、声明数缺失和实例重新等待。对照[普通规则样本](roster.test.yml)，同样持续返回旧空表，六分钟时仍无告警。

**2026-12-17 实测**　macOS 26.5 arm64、CPython 3.13.7、真实 Prometheus 和 promtool 3.16.0。对照[官方发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)的校验清单核对 darwin-arm64 压缩包 SHA-256 `f7c71b553316f822bdd860a3ea527ebefb2f8e944e5b7dfd419ae2653cf3ba01`。合成名单和订单指标端由回环 HTTP 提供，抓取和求值均每秒一次。

[脚本](verify_snapshot.py)先发布新鲜空表，再注入已核验约 170 秒的空表并保持响应不变，等待真实过期和两次独立的两分钟告警。中途变更失败原因，核对同一告警起点。刷新名单后仅 A 可抓，随后 B 加入发现，从 503 恢复到 200。最后在发现尚未移除 A、B 时发布已核验的零实例名单。

```text
PASS frozen empty HTTP=200 up=1 valid=1->0 unknown=pending->firing
PASS stale B / no time / future / only 1 of 2 / HTTP=503: same unknown activeAt
PASS refreshed A+B discovery A: unknown cleared, only B pending->firing
PASS B 503 same activeAt, B 200 clears; verified zero valid=1 alerts=0
```

这里验证的是单个稳定名单端点和单环境的采集覆盖。相同人数但身份错误、快照在有效期内回退、多个发布者并发写、真实伸缩控制面和通知投递均未验证。

[官方时间和标量函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [规则组求值顺序](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md) · [集合匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [等待期](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md)
