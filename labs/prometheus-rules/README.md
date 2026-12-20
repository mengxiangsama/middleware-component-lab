# Prometheus 订单服务抓取告警实验

已知目标抓取失败用下方规则。若两台中消失一台也要告警，直接看[固定名单与真实抓取](#orders-coverage)。弹性伸缩看[动态名单](#dynamic-roster)，名单可能断更或少传实例时看[快照核验](#roster-snapshot)。生产和预发有同名目标时看[分环境核对](#roster-environment)。同环境跨集群重名或同号换址时看[分集群核对](#roster-cluster)。

## 已知目标的抓取失败

上线告警前，用固定的指标样本检查等待时间、触发时刻、恢复和标签，避免一次短暂抓取失败就报警，或修改规则后无法发现行为变化。本节默认使用 Prometheus **3.16.0** 镜像内的真实 `promtool` 规则求值器；输入是测试样本，无需启动订单应用或等待真实的几分钟。

规则见 [alerts.yml](alerts.yml)：当 `up{job="orders"} == 0` 持续满足 `for: 2m`，触发 `OrdersTargetDown`。每个实例按自己的标签分别累计等待时间。`severity: page` 随告警输出，`summary` 引用实例标签，便于后续接入通知路由。

## 接入步骤

需要可运行 Linux 容器的 Docker，以及 Bash、Zsh 或 POSIX Shell。首次运行需要联网拉取 `prom/prometheus:v3.16.0`。从仓库根目录执行：

```bash
sh labs/prometheus-rules/verify.sh
```

脚本输出版本，用 `promtool check rules` 和 `promtool test rules` 检查五套规则与样本。实验目录以只读方式挂载，容器禁用网络且退出后自动删除，不占用服务端口。规则文件能通过语法检查，并不代表其触发行为符合预期，必须同时检查规则测试的结果。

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

<a id="roster-environment"></a>
## 生产和预发都叫 orders-a，怎样防止互相掩盖？

**解决什么业务问题？** 生产 A 从发现中消失，预发同名 A 仍能抓到。仅按名字核对会漏报。若预发名单也出错，生产的告警仍要继续计时。

**建议怎么使用？** 已有一个跨环境抓取的 Prometheus，每个环境各有一份完整、独立的名单时，采用[分环境核对](../../docs/scenarios/order-service-monitoring.md#roster-environment)。只有一个环境时选[单环境快照](#roster-snapshot)，可以省去维护环境清单的工作。

### 在哪里接入

[规则文件](roster-environment.yml)单独加载到 `rule_files`，不与其他订单覆盖规则对同一批目标重复告警。[联调脚本](verify_environment.py)的 `publish` 生成业务发现文件，`main` 配置两个名单端，[启动器](verify_coverage.py)配置一秒抓取和求值。以下为最小配置示意，替换端口并按实际环境提供指标。

```yaml
rule_files: [roster-environment.yml]
scrape_configs:
  - job_name: orders
    file_sd_configs:
      - files: [targets.json]
  - job_name: orders-roster
    honor_labels: false
    static_configs:
      - targets: ["127.0.0.1:9101"]
        labels: {environment: prod}
      - targets: ["127.0.0.1:9102"]
        labels: {environment: stage}
```

`targets.json` 的两个目标有意使用相同的业务 ID。两边的名单端各按[快照格式](#roster-snapshot)提供独立的核验时间、应有数 1 和 `order_instance="orders-a"`。名单抓取自身的 `instance` 保留为源地址。环境由抓取配置赋值，不依赖指标正文或仅供外发的标签。

```json
[
  {"targets":["127.0.0.1:9201"],"labels":{"environment":"prod","instance":"orders-a"}},
  {"targets":["127.0.0.1:9202"],"labels":{"environment":"stage","instance":"orders-a"}}
]
```

1. 在 `orders:env_expected` 中独立列出预期环境。即使两个名单目标都消失，仍有基准。未列出的环境不会自动纳入检查。新增、下线时同步调整预期范围。
2. 每环境只允许一个成功且唯一的名单来源。核验时间和声明条数各一条，必须来自这个来源。时间年龄在 0 到 180 秒内，原始行数、有效且不重复的 ID 数和声明数三者相等才有效。只给成员数补零，缺表头不能算零实例。两份名单切换期间若有重叠，受影响环境先显示未知，等单一来源恢复后重新计时。
3. 查询 `orders:env_roster_valid`，每个预期环境应有一个 0 或 1。没有序列先查规则加载和求值。只对有效环境映射业务 ID，用 `unless on (environment, instance)` 扣掉成功抓取的同环境业务目标。单个环境名单无效时查名单源，其他环境保持判断。重发同一快照沿用原时间，修复后重新核验，不用新时间掩盖旧名单。
4. 分别查 `up{job="orders"}`、`up{job="orders-roster"}` 和 `ALERTS{alertname=~"OrdersEnv.*"}`。通过 `/api/v1/alerts` 核对 `activeAt`。发现短暂交错可在等待期内消退。仅恢复抓取不能证明可以接单。

### 运行与核对

将[同一份官方发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)中的两个原生命令加入 PATH，准备 Python 3.11+，从仓库根执行。第一条用固定时钟，第二条约三分钟，使用随机回环端口和临时数据，退出时关闭实例并删除数据。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_environment.py
```

**2026-12-18 实测**　macOS 26.5 arm64、CPython 3.13.7、Prometheus 和 promtool 3.16.0，darwin-arm64 发行包 SHA-256 与[上节](#roster-snapshot)一致。订单与名单是合成 HTTP 目标。真实 Prometheus 读文件发现并抓取四个端点。先移除生产 A，按名称的对照查询为空，而新规则仅报生产缺失。预发名单从 503 变为 200 旧表，两个告警分别从自己的起点等待两分钟。脚本核对首个 firing 样本时间和各自的 `activeAt`，恢复后再验证生产单独退役。

```text
PASS stage A up, prod A absent: name-only misses, prod A pending
PASS stage roster 503 -> stale 200: stage unknown and prod A fire after 120s each
PASS stage recovered, prod A rejoined HTTP=503: only prod firing, same activeAt
PASS prod A HTTP=200: both environments covered, alerts=0
PASS prod retired: valid zero, stage still expects A, alerts=0
```

[固定时钟样本](roster-environment.test.yml)另验两边同时缺同名实例、名单恢复后实例重新等待、整份名单源消失、重复源、过期边界、混入旧源、缺表头与成员错误。两种检查均未验证真实伸缩平台、接单能力或通知链路。环境内 ID 必须唯一。若同一环境的多个集群复用名字，改用[按集群核对名单与地址](#roster-cluster)，当前分环境规则不能自动区分。上游同数错人、有效期内回退和监控自身停机仍需额外证据。

[官方标签冲突处理](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/configuration.md) · [集合匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [同组求值顺序](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md) · [等待与告警状态](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md)

<a id="roster-authority"></a>

## 订单名单还是两台，却把 B 换成 C，监控能看出来吗？

**同样数量不证明是同一份名单。** 单场景中，采集作业可能把已批准的 A/B 读成 A/C，核验时间又很新。建议从独立审批面取得当前版号和精确成员，用双向集合差找多报、漏报；两边都健康且范围一致才判断目标抓取覆盖。两份必须独立，不能用同一缓存生成两个接口。固定实例且不动态调整时，用[固定名单](#orders-coverage)更简单。

1. 给同一环境分别抓 `orders-roster` 与 `orders-authority`，后者应读真正已批准的发布记录。均用[原快照指标格式](#roster-snapshot)，再加 `orders_roster_revision 8`。每个 job 只允许一个源，revision 是可精确表示的正整数（最多 2^53）；指标时钟必须可信。滚动更新时能短暂不一致，不发虚假的实例缺报。
2. 先给业务目标[添加抓取地址标签](#approved-handover)，再只装 [roster-authority.yml](roster-authority.yml) 的覆盖告警，别并载旧的同作用域覆盖告警。规则先对两侧健康、新鲜、唯一及数量分别校验，再比较版号和精确成员。按指标 `order_instance` 做双向 `unless`；相同数量但身份不同仍无效。已审批与实报共同报空才是已知空，单边抓取失败仍是未知。
3. 查 `orders:roster_authority_valid`（0/1）、`orders:roster_members_mismatch:count`、两侧 `up` 和 revision。不一致的来源告警持续两分钟后触发；名单恢复才对确实缺少的业务实例单独计时。差集为零只代表可见样本身份没有差集，不代替健康或版本。此规则不能发现两端共同回退且时间也被错更新；实际要结合可信的审批版本存储及独立回档防护。
4. [运行配置与断言](verify_authority.py)给出三个抓取作业。多环境仍用[分环境核对](#roster-environment)，如需合并语义要按各环境分别校验，本例不直接组合。

在仓库根执行（本机有 Prometheus 3.16.0、promtool 和 Python 3；规则单测也可用原 Docker 模式）：

```sh
PROMTOOL="$(command -v promtool)" sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_authority.py
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、CPython 3.12.16、真实 Prometheus/promtool 3.16.0。两个真实回环抓取源各报两名，批准 A/B、实际 A/C 时差集 2，覆盖未知；名字修对但退回旧版仍是同一次未知告警。下发正确版本后，仅 B 缺失；恢复发现则清除。双方空有效，批准源 503 不算空。另用[规则时间序列](roster-authority.test.yml)验证两分钟告警时间。合成名单，未接真实伸缩控制面、Alertmanager 或跨环境联动。

官方资料：[PromQL 集合运算](https://prometheus.io/docs/prometheus/latest/querying/operators/#logical-set-binary-operators) · [规则单测](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)。

**订单工单的恢复凭据。** [动态名单告警投递和复核](../../docs/scenarios/order-service-monitoring.md#roster-ticket)使用同组新增的 `orders:approved_target_success_seconds`。核准名单有效、该实例仍在名单且只有一个目标并采集成功时，记录原始抓取时间。2026-12-18 在 macOS arm64 上用 Prometheus/promtool 3.16.0 验证旧样本时间不会随规则求值更新。见[规则样本](roster-authority.test.yml)和[工单实测](../alertmanager-webhook/README.md#roster-ticket)。

<a id="approved-handover"></a>
## B 换地址，告警为什么先于工单恢复？

**解决什么业务问题？** 两个名单源都批准 A、B，每个逻辑实例只应有一个抓取地址。B 旧址报 503，新址返回 200。旧规则从应到集合里扣掉任意成功的 B，工单却要求只有一个 B。于是值班页看不到 B 的告警，也查不到可用的恢复凭据。

**建议怎么使用？** 在一个环境、一个集群内，按逻辑实例保持告警，用当前这次求值产生的[抓取凭据](roster-authority.yml)判定能否解除实例告警。若允许同号多副本并存，应先定义副本标识和应到数。多个集群集中求值见[分集群规则](#roster-cluster)，那份规则没有双源审批与工单联调。

### 先改抓取配置，再切换规则

将下面的地址映射加到 `orders` 作业的 `relabel_configs`，放在地址改写之后。保留发现层提供的稳定 `instance`，从实际抓取地址另取 `scrape_target`。参见[完整测试配置](verify_authority.py)和[官方重标记配置](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/configuration.md)。

```yaml
relabel_configs:
  - source_labels: [__address__]
    target_label: scrape_target
```

1. 先查 `up{job="orders",scrape_target=""}` 应为空，再逐台比对 `up{job="orders"}` 与发现层的地址。缺少地址标签时，即便只有一条成功序列，新规则也不确认。迁移时等旧标签序列退出，评估新增时序和地址可见范围，再换用上节同一个规则文件。
2. 两名单一致有效且 B 仍须在场时，先数 B 的**全部**可见 `up` 序列。仅有一条、有地址且值为 1 时，记录原始采样时间。按顺序在同一组内求值，实例告警只扣除当次写出的记录。地址只用于区分序列，不进告警标签，避免换址重置两分钟计时。
3. 查 `orders:roster_authority_valid`、`up{job="orders",instance="orders-b"}`、`ALERTS{alertname="OrdersApprovedTargetUnconfirmed",instance="orders-b"}` 及 `orders:approved_target_success_seconds{instance="orders-b"}`。重叠时对照发布单核实要保留的地址，修正发现配置后再等抓取。若名单失效，转[未知告警和复核流程](../alertmanager-webhook/README.md#roster-ticket)，不能据实例告警消失关工单。

**2026-12-21 规则验证**　macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。按[上节命令](#roster-authority)检查七组规则并执行双源回环抓取。旧版在相同名单下实抓到 B 从单个 0 变成 0/1 再到 1/1，后两步告警和凭据皆空。[规则样本](roster-authority.test.yml)验证第 5 分钟一好一坏仍待确认，第 9 分钟双好仍告警，第 10 分钟单条成功但缺地址也不解除。改成只数成功序列或取消地址要求，测试均失败。另用单址回环对照，B 抓取为 1 但缺少地址标签时仍有告警且无凭据，在发现配置中为同址补回标签、旧序列退出后告警清除并取得一条凭据。实际 Webhook 和 SQLite 结果见[换址联调](../alertmanager-webhook/README.md#approved-handover)。

**限制**　只核对查询时可见的序列。尚未采样的地址、相同标签被合并的目标和地址背后的实例复用都可能漏判。双地址同时出现前若只有新址可见，不能保证计时连续。规则记录的生成时间和记录值所指的原始采样时间不同，后者还要通过工单的时间检查。

<a id="roster-cluster"></a>
## 同环境两个集群重名，换址期间如何认定恢复？

**解决什么业务问题？** 生产东区、生产西区、预发东区各需一台 `orders-a`。生产东区的实例消失后，西区的成功抓取不应替它消除告警。交接时若旧地址报 503，新地址正常，仍需知道哪一侧多出了地址、何时只剩一个有效目标。

**建议怎么使用？** 在[集中监控订单实例](../../docs/scenarios/order-service-monitoring.md#roster-cluster)时，若每个逻辑实例约定只有一个地址，名单按 `environment, cluster` 分开判断，覆盖按 `environment, cluster, instance` 计算。换址期间保留各地址的抓取结果，告警只按这三个稳定标签区分。多地址是合法常态或只要任一副本能接单时，这个标准过严。若各环境内实例名唯一且只有一份环境名单，可用[分环境方案](#roster-environment)。只问业务是否就绪，另看[就绪探测](../prometheus-blackbox-http/README.md)。

### 抓取和规则配置

1. 将 [roster-cluster.yml](roster-cluster.yml) 单独加入 Prometheus 的 `rule_files`，替换相同目标范围内原有的覆盖规则。前三条记录声明独立的应监控范围，示例为 `prod/east`、`prod/west`、`stage/east`。新增集群时先明确纳管范围，退役也要按批准结果更新。仅靠发现结果构造这个集合，会漏掉整份名单源消失的集群。
2. 每个范围只抓一个 `orders-roster` 端点，使用[快照格式](#roster-snapshot)。配置给它可信的环境与集群，保留默认的源地址 `instance`。同一快照必须包含核验时间、声明人数和逐人记录。缩到零时仍要报两项表头。只有成功重新核验才能刷新时间。接口异常时保留旧时间或返回错误。
3. 业务目标通过文件发现提供 `environment`、`cluster` 和稳定的 `instance`。在 **orders 抓取任务**下保留地址，配置如下。若同号目标被写成完全相同的时间序列，规则无法还原有几个地址。地址进入原始指标会增加时间序列数量，注意地址变动频率及标签访问范围。

```yaml
relabel_configs:
  - source_labels: [__address__]
    target_label: scrape_target
```

[可运行配置](verify_cluster.py)的 `publish` 用临时文件替换发现清单，`configuration` 将上述配置追加到[基础抓取配置](verify_coverage.py)的业务任务，再配置三个名单端。名单端与业务端都保持 `honor_labels: false`。名单成员的业务编号来自 `order_instance`，不拿名单端自己的地址匹配业务实例。

### 值班时怎样核对

| 查询 | 读数与处理 |
| --- | --- |
| `orders:cluster_valid` | 每个登记范围应有一个值。1 表示本范围只有一个成功且唯一的来源，时间年龄在 0 到 180 秒之间，表头唯一、行数与有效去重成员数均等于声明人数。0 表示覆盖未知，先修来源与快照。登记范围缺序列时检查规则加载与求值。 |
| `orders:cluster_required` | 有效名单里的逐台预期。合法空表没有成员，须与上一项的 1 一起看。 |
| `orders:cluster_targets` | 按逻辑实例统计所有可见的 `up` 序列，包括失败。没有发现目标时可能没有序列。已退役地址仍可出现在这里。 |
| `orders:cluster_confirmed` | 只有名单有效、仍被要求、恰有一条序列且带地址并抓取成功才出现。先过滤成功再计数会把一好一坏看成唯一成功。 |
| `ALERTS{alertname=~"OrdersCluster.*"}` | 查看各自的 pending 或 firing。另用 `/api/v1/alerts` 的 `activeAt` 核对同一故障的起点。 |

分别用下列两条查询找出未确认的实例和同号重叠的抓取地址。第二条也会显示未纳入当前名单的重叠地址，是否在册另查 `orders:cluster_required`。

```promql
orders:cluster_required unless on (environment, cluster, instance) orders:cluster_confirmed
```

```promql
up{job="orders"} and on (environment, cluster, instance) (orders:cluster_targets > 1)
```

同一实例消失、返回 503、换址重叠都延续 `OrdersClusterTargetUnconfirmed`。核对发现和实际发布归属，修好错误标签或撤下确已退役的地址，等待下一次抓取和规则求值。不要仅凭其中一个地址成功就删除另一个。授权转为零实例会撤销该范围内的预期，旧地址还能抓到也要另查下线进度。

名单无效时该集群的逐台告警会退出，`OrdersClusterRosterUnknown` 单独等待两分钟。若两者都没在 firing，仍应区分处于等待期、名单无效、确已缩容和采集恢复。名单恢复后未确认的成员重新计时。重试发布同一名单要沿用稳定标签，通知分组和去重也应保留环境、集群与实例。规则只读取指标，不操作订单或外部工单。

### 运行与证据

准备 Python 3.11+ 标准库和 [Prometheus 3.16.0 官方发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)。将同一版 `promtool` 和 `prometheus` 放在当前终端的 PATH，仓库根目录运行。第二条使用本机回环随机端口和临时数据目录，实际等待两分钟的告警计时，预留三至四分钟。使用普通 Python 模式，脚本会拒绝关闭断言的 `-O`。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_cluster.py
```

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、Prometheus 与 promtool 3.16.0。真实 Prometheus 每秒抓取并求值，HTTP 业务目标、名单与文件发现均由本地脚本提供。关键输出如下。

```text
PASS east absent, west and stage healthy: environment-only misses, prod/east pending
PASS east missing and west roster 503 fire independently after 120s; stage clear
PASS west restored; east 503 -> [0,1] -> [1,1]: one alert, same activeAt
PASS one healthy replacement clears east; retired address still up but no longer confirmed
PASS approved east zero leaves west and stage required
```

第一项对照从生产东区应到名单里按 `on (environment, instance)` 扣掉任一 `up{job="orders"} == 1` 的目标，西区的成功抵消了东区缺口。原[分环境规则](roster-environment.yml)要求一个环境只有一份名单，直接接入同环境两份名单会判来源不唯一。两者都无法按集群判定缺哪台。第二项从每条告警的首次 firing 样本减去自己的 `activeAt`，两者均为 120 秒。该数字不含发现和首次求值前的等待。

[固定时钟样本](roster-cluster.test.yml)单独核对两侧同时缺员、缺集群或地址标签、名单源消失或重复、混入旧来源、180 秒过期边界、恢复后重新等待，以及授权缩零后旧端点仍然成功。只保留一个地址不能证明它仍是原来的 Pod。未测实际伸缩平台、同数错人、规则重载、跨监控副本去重、告警投递或实际接单。名单与批准版的核对另见[单环境方案](#roster-authority)，没有与本规则组合实测。

官方资料见[目标标签配置](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/configuration.md)、[集合运算](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md)、[同组求值](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md)、[告警状态](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md)与[规则样本](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md)。
