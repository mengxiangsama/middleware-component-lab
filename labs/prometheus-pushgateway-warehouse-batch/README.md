# Prometheus Pushgateway 保存仓库对账批任务的指标

仓库对账任务运行结束后会退出，监控系统仍需要看到该仓库最近一次对账的未匹配发货单数和运行耗时。批任务可在结束时把指标推送到 Pushgateway，Prometheus 再从固定地址读取各仓库的结果。

| 组件 | 在项目里的用法 |
| --- | --- |
| 仓库对账批任务 | 结束时把未匹配发货单数、耗时等指标发送给 Pushgateway。 |
| Pushgateway | 以 `job` 和 `warehouse` 为键缓存最近一次提交的指标。 |
| Prometheus | 定期抓取 Pushgateway 的 `/metrics`，查询各仓库的对账结果。 |

## 接入步骤

1. 为整个对账任务设置稳定的任务名，为每个仓库使用独立的分组键。本例使用 `/metrics/job/shipment_reconciliation/warehouse/shanghai`。HTTP `PUT` 会用本次提交的全部指标替换这个分组。
2. 将 Prometheus 抓取地址指向 Pushgateway 的服务地址，通过 `honor_labels: true` 保留批任务的 `job` 标签。示例中两个服务运行在同一台机器。

   ```yaml
   scrape_configs:
     - job_name: batch_pushgateway
       honor_labels: true
       static_configs:
         - targets: ["127.0.0.1:9091"]
   ```

3. 查询 `shipment_reconcile_unmatched_shipments{job="shipment_reconciliation"}` 只能查看各仓最后推送的原始数值。判断是否仍可使用，请看[业务成功时间与缺报告警](#result-freshness)。Pushgateway 会继续暴露最近一次写入的指标。仓库永久下线时，通过同一分组 URL 发出 `DELETE` 清理其指标。

## 运行与验证

需要 Python 3。以下命令以 macOS ARM64 为例，校验 Pushgateway 1.11.4 的官方发行包并从仓库根目录运行测试。其他平台可以把对应的官方可执行文件路径传入脚本。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  dist=pushgateway-1.11.4.darwin-arm64
  asset="$dist.tar.gz"
  release=https://github.com/prometheus/pushgateway/releases/download/v1.11.4

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' ea2f59f76ba498268efb0b8d6fb0aa0bf428ee74e24301531b30e9eed5222041 "$asset" |
      shasum -a 256 -c
    tar -xzf "$asset" --strip-components 1 "$dist/pushgateway"
  )
  python3 labs/prometheus-pushgateway-warehouse-batch/verify.py "$runtime_dir/pushgateway"
)
```

脚本启动独立的 Pushgateway，只监听本机回环地址，并用 HTTP 提交、读取和删除合成批任务指标。实测上海、北京各有一组数据。上海第二次提交只带未匹配单数，因此同组旧耗时被移除，北京的两项指标保持原值。删除上海分组后，脚本轮询 `/metrics` 直到确认只剩北京分组的实验指标。

```text
Two groups: shanghai unmatched=3 duration=0.5; beijing unmatched=7 duration=0.75
Shanghai PUT: unmatched=1, old duration removed, Beijing unchanged
Shanghai DELETE: group removed, Beijing retained
```

## 官方资料

- [Prometheus Pushgateway v1.11.4 发行说明](https://github.com/prometheus/pushgateway/releases/tag/v1.11.4)
- [Pushgateway HTTP API](https://github.com/prometheus/pushgateway/tree/v1.11.4#api)
- [Prometheus 批任务适用场景](https://prometheus.io/docs/practices/pushing/)

<a id="result-freshness"></a>

## 旧的零差异仍在被抓取，如何判断各仓对账结果能否使用？

**解决什么问题？** 上海上次未匹配 0 单。批任务这次没完成时，原始查询仍会返回 0，甚至 `up` 仍是 1。重新推送旧值还能刷新网关接收时间。

**建议怎么使用？** 当对账结果已经在业务侧成功提交，用稳定的任务名和仓号一起提交该次完成时间及单数。Prometheus 以独立名单判断谁应上报。看板只使用当前有效值，保留缺失行，避免把过期或缺报补成 0。需要精确证明某个营业日、班次或任务实例时，应另查逐次执行记录。

### 在批任务和监控端接入

1. [上报函数](verify.py)使用完整 `PUT /metrics/job/shipment_reconciliation/warehouse/shanghai`。例如已确认结果为 `unmatched=0`、完成时间为 `finished_at`，调用 `push(port, "shanghai", 0, completed_at=finished_at)`。示例客户端限定回环地址。时间是 Unix 秒，作为 Gauge 的值，不能填抓取时间、重试时间或毫秒数。若还需要耗时指标，每次一并提交。单独提交单数会删除原时间指标。
2. [抓取配置](prometheus.yml)的 `honor_labels: true` 保留业务任务名。Prometheus 自动生成的 `up` 仍用抓取任务名 `batch_pushgateway`。示例每秒抓取、每秒求值。独立维护[规则文件](freshness.yml)里的两个预期仓，按需替换。新仓开始考核前先约定首报时限，永久退役先停考核再清理旧分组。
3. 每仓每个结果指标只允许一个样本，时间与单数标签必须一致。成功时间为正，未匹配单数为非负整数。以 `time() - shipment_reconcile_last_success_timestamp_seconds` 计算结果年龄。示例显示范围为 0 到 3600 秒，告警等待 2 秒，等待期也不显示无效结果。不要直接把这一小时窗口套到每日任务。
4. 一个仓库只允许一个按顺序发布的写入者。提交超时先核对业务结果，确认尚无更新批次才可按原时间和原内容重试。相同分组重试会替换整组，Pushgateway 无法拦截晚到的旧批次。不要用动态批号作标签来解决写入竞争。

### 查数与恢复

在 Prometheus 查询下列指标。看板用预期列表保留每个仓，按仓关联结果，不要对缺失行补零。

```promql
shipment_reconcile:expected
up{job="batch_pushgateway"}
shipment_reconcile:age_seconds
shipment_reconcile:current_unmatched
ALERTS{alertname=~"Reconciliation.*",alertstate="firing"}
```

| 观察到的状态 | 建议动作 |
| --- | --- |
| 当前值有 0 | 通过时效检查的推送值为零。若早班重推也能写入同组，请[按到期班次核对](#latest-due)。逐班核对见[独立回执采集](#shift-monitor)，任务是否启动另查调度记录。 |
| `ReconciliationResultExpired` | 对比业务时间和 `push_time_seconds`。有新推送却仍过期时查原始回执，按业务规则补跑缺失批次。单纯重传旧结果不能解除。 |
| `ReconciliationClockAhead` | 检查秒和毫秒、业务时钟和监控时钟。核实原完成时间后重新上报。 |
| `ReconciliationReportMissingOrInvalid` | 查是否漏仓、不完整 PUT、分组重复或同组多样本。核实归属后只删除多余的确切组，再从已提交结果恢复完整的一组。 |
| `ReconciliationGatewayUnavailable` | 优先恢复采集入口。例程停止网关后没有当前数，只有网关告警。无持久化重启后原组消失，此时才逐仓核对缺报。 |

### 实际运行

[macOS ARM64 脚本](verify-macos.sh)校验两个官方包的 SHA-256，调用 promtool 检查配置、回归上方分组例程，再启动[双进程联调](verify_freshness.py)。需 Python 3、curl、tar、shasum 和下载网络。已下载并核验相同版本二进制的环境也可直接调用下方第二组命令。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh
```

```sh
lab=labs/prometheus-pushgateway-warehouse-batch
promtool check config "$lab/prometheus.yml"
python3 -B "$lab/verify_freshness.py" "$(command -v pushgateway)" "$(command -v prometheus)"
```

**2026-12-15 验证**　macOS 26.5 arm64、CPython 3.13.7、Pushgateway 1.11.4、Prometheus 和 promtool 3.16.0。仅在临时目录、随机回环端口运行。独立推送进程退出后，通过 Prometheus 的 `/api/v1/query` 查结果，`/api/v1/alerts` 核对实际触发及解除。把一条合成结果的业务完成时间设在约 3592 秒前，先确认有效，再让真实时钟越过 3600 秒，没有等待一整小时。重推后同一仓的网关接收时间变新，抓取样本时间比业务完成时间晚超过一小时，过期告警仍在。

```text
PASS fresh: Shanghai=0, Beijing missing -> 3, alert cleared
PASS stale: up=1, raw Shanghai=0, fresh scrape and retry, expired alert still firing
PASS invalid: future clock -> incomplete PUT -> full result, Shanghai=0 restored
PASS ambiguous: extra group and multi-sample PUT each hid Beijing, repair restored 3
PASS gateway down: no current counts, one gateway alert, no warehouse alerts
PASS empty restart: both missing -> only Shanghai missing -> 0 and 3, no alerts
```

只有单网关、单任务名和两个合成仓库。多租户或多网关需扩展匹配键并约束来源。未验证真实对账算法、计划班次、并发写入裁决、Prometheus 自身不可用、跨机时钟同步、持久化恢复、Alertmanager 或通知送达。

[Pushgateway API 与时间语义](https://github.com/prometheus/pushgateway/blob/v1.11.4/README.md) · [批任务推送边界](https://prometheus.io/docs/practices/pushing/) · [集合运算](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [告警规则](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md) · [Prometheus 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) · [返回业务场景](../../docs/scenarios/shipment-reconciliation-freshness.md)

<a id="shift-monitor"></a>
## 一小时内成功过，早一班缺回执还会告警吗？

**解决什么业务问题？** 上海仓刚推送未匹配 0 单，早一班的结果却没提交。补跑早班后发现 7 单差异。运营既要看到最新一班仍为 0，也要知道哪一班缺结果，补跑不能覆盖最近一班。

**建议怎么使用？** 只关心最近一次结果是否过期时，用[时效规则](#result-freshness)。只做班次稽核时，直接查[排班和回执](../mysql-shipment-shift-coverage/README.md)。同时需要实时展示与逐班告警时，用下述两路采集。两路能分别失败，任何一路失效都不能靠另一路替它作证。

### 在项目中接入

1. 计划服务生成一份独立的预期清单，按仓列出窗口内的开班时刻、宽限截止和输入版本。写入[计划表](../mysql-shipment-shift-coverage/schema.sql)的过程也可能漏行，不能从待检查的表反推预期值。例程用单独给定的固定清单和 UTC 左闭右开窗口，要求每个预期仓至少有一班。
2. 对账任务先把核对结果按原仓库、原班次和输入版本提交到 MySQL，再把**最新一班**的未匹配单数和业务成功时间按仓推给 Pushgateway。它按分组覆盖结果。重推使用原成功时间。补早班只补原班次回执，不对最新组做 PUT。下文另有一次[故意违反此约定的对照](#latest-due)。生产有多个发布者时仍需控制写入顺序。
3. [班次采集端](shift_exporter.py)在每次抓取时用独立只读账号查数据库时间，再执行一次[班次覆盖 SQL](../mysql-shipment-shift-coverage/coverage.sql)。先核对每个仓的排班集合，完全匹配才统计已提交、到期缺回执、待完成三种班次数。数据库查询失败返回 HTTP 503，不沿用上次成功值。明细留在 MySQL，指标不带班次 ID。
4. Prometheus 用[双目标配置](prometheus-shifts.yml)分别抓取网关和采集端。[班次规则](shift-rules.yml)复用[时效规则](freshness.yml)里的独立预期仓库名录。实验每秒抓取和求值，告警持续 2 秒才触发。部署时按实际班次、数据库预算和容忍延迟调整。抓取服务只在测试时启动，真正接入时应在业务环境提供受控的监控端点。

采集端入口是 `exporter(cfg, start, end, expected)`，见[完整调用和回环配置](verify_shifts.py)。`cfg` 是可读取两张表的 PyMySQL 连接参数，`start`、`end` 是 UTC 时间，`expected` 按仓列出 `(开班时间, 宽限截止, 输入版本)`。保持采集上下文存活时从返回端口抓取 `/metrics`。静态配置里的 9091 和 9108 仅为示意，脚本改为随机端口并在退出时关闭。仓库名单或有效窗口切换前必须同步更新清单和规则，示例不会自动切窗。

### 看板怎么判读

```promql
shipment_reconcile:current_unmatched
shipment_reconcile:shift_count{state="overdue"}
shipment_reconcile:shift_count{state="pending"}
shipment_reconcile:shift_count{state="reported"}
ALERTS{alertname=~"Reconciliation.*",alertstate="firing"}
```

| 观察 | 应对 |
| --- | --- |
| 最新单数为 0，`ReconciliationShiftOverdue` 触发 | 查同窗口的覆盖 SQL，定位 `OVERDUE_NO_RECEIPT` 的原班次和输入版本。先核对在途任务与失败记录，再决定补跑。 |
| 到期缺回执为 0，待完成为 1 | 仍有一个班次没到截止，不能宣称整天齐报。即使全已报，未匹配单数也要逐班看。 |
| `ReconciliationPlanMismatch` | 本仓覆盖数留空，核对漏行、同样的行数却不同的开班时间、截止或版本。修复前不要按错误的计划补跑。 |
| `ReconciliationUnlistedWarehouse` | 窗口内出现清单外的仓，另查计划与名录，已知仓仍单独核对。不能把已知仓合计当全量。 |
| `ReconciliationLedgerUnavailable` | 班次指标留空。检查采集进程、查询权限、审计窗口和数据库。仅凭成功推送仍不能证明每班齐报。 |
| `ReconciliationGatewayUnavailable` | 最新单数留空。独立读库正常时仍能核对班次，恢复网关后按可信记录重发最新结果。 |

### 运行和证据

2026-12-15，macOS 26.5 arm64，Python 3.13.7、PyMySQL 1.1.2、MySQL Community 8.0.46、Pushgateway 1.11.4、Prometheus 和 promtool 3.16.0。非 root 用户准备 Python 3 和 pip、curl、tar、shasum，需能下载发行包和驱动。在仓库根执行：

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh --shifts
```

[脚本](verify-macos.sh)默认校验三个发行包摘要，通过 promtool 检查配置，使用临时数据和随机回环端口。[联调断言](verify_shifts.py)通过真实 Prometheus 查询和告警接口观察触发与解除，在未提交和回滚阶段都等新的抓取和规则求值。下方保留当日输出。新版[增加迟到覆盖验证](#latest-due)，北京先报早班零单，初始推送由 0/3 变为 0/0，最后仍需核对 `temporary instance removed` 和退出码 0。若已有经过校验的同版本工具，`LAB_PROM_BIN_DIR` 可指向包含三个可执行文件的目录，`LAB_MYSQL_MAC_ROOT` 与 `LAB_PYMYSQL_DIR` 分别指定 MySQL 安装根和驱动目录。它们仅供复用本地程序，仍启动新的测试实例。

```text
PASS latest 0/3; Shanghai reported=1 overdue=1 pending=1; Beijing plan incomplete
PASS wrong start, deadline or revision invalidates Beijing only; repair leaves Shanghai overdue
PASS unlisted warehouse alerted separately; both expected warehouses remain visible
PASS uncommitted backfill and rollback both leave the earlier shift alert firing
PASS commit clears overdue; replay and conflict preserve earlier 7, latest 0, pending 1
PASS ledger SELECT revoked: HTTP 503, coverage unknown, latest still 0/3; grant restores counts
PASS gateway stopped: latest hidden, committed shift counts still available
```

**恢复边界**　同班同版本同结果可重放，改为 9 的冲突重试不能覆盖原 7。该班回执的提交表明现在有结果，不能证明截止时已提交。查不到回执也不能断言调度器从未启动。放行前应回查业务账本，两路抓取没有共同事务快照。此处使用手工指定的合成结果和固定排班，未验证调度执行历史、真实对账算法、发布竞态、动态换班、多网关、跨日切窗、采集容量、告警送达或 Prometheus 自身故障。

[InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL 外键](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html) · [抓取目标与 up](https://prometheus.io/docs/concepts/jobs_instances/) · [Prometheus 3.16.0 配置示例](https://github.com/prometheus/prometheus/blob/v3.16.0/documentation/examples/prometheus.yml) · [告警 API](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/api.md) · [Pushgateway 1.11.4](https://github.com/prometheus/pushgateway/blob/v1.11.4/README.md) · [按业务问题选方案](../../docs/scenarios/shipment-reconciliation-freshness.md#shift-monitor)

<a id="latest-due"></a>
## 早班迟报后，怎样保住到期班次的差异数？

**解决什么业务问题？** 同仓早班、晚班都刚完成，早班最后一次 PUT 把网关里的晚班差异覆盖了。用结果年龄排除昨天的旧数，仍可能漏掉今晚的 3 单。

**建议怎么使用？** 要按班次处理差异时，把[最近已到期班次](../../docs/scenarios/shipment-reconciliation-freshness.md#latest-due)作为单独的看板列。继续用时效列排查推送链路，用逐班覆盖列查缺报。仅关心顺序可控的最近上报时，用原来的[时效规则](#result-freshness)即可。

### 选班和恢复

沿用[双目标配置与接入方式](#shift-monitor)。[采集端](shift_exporter.py)用 MySQL 的 UTC 时间判断是否已过宽限截止，复用同一次[计划左连接回执](../mysql-shipment-shift-coverage/coverage.sql)的结果。每仓先在窗口内满足 `due_at <= checked` 的计划中选开班时间最大的那行，再读它的单数。先过滤出有回执的行会让前班的零掩盖本班缺报。按截止时间排序也会选错，实验中上海早班比晚班晚 3 分钟截止。

在 Prometheus 中分别执行以下即时查询。按 `warehouse` 左连接预期名单，关闭看板的缺值填充和沿用上次值。

```promql
shipment_reconcile:expected
shipment_reconcile:due_reported
shipment_reconcile:due_unmatched
shipment_reconcile:current_unmatched
```

| 到期班次已报 | 差异数 | 如何处理 |
| --- | --- | --- |
| 1 | 0 或正数 | 取该班已提交结果。其他班仍可能缺报，另查 `shipment_reconcile:shift_count{state="overdue"}`。 |
| 0 | 空 | 该班缺报。查任务与事务状态，按原班次、原输入版本补交。同值可重放，冲突先核实。 |
| 空 | 空 | 查 `up{job="shift_ledger"}` 和 `shipment_shift_plan_valid`。两者均为 1 时，对照窗口确认是否还没有到期班次。 |
| 1 | 空 | 回查 MySQL 原值。本例只输出小于 2 的 53 次方的非负整数，避免大整数在浮点样本中失真。 |

[记录规则](shift-rules.yml)只采信当前抓取成功且清单相符的仓。每仓最多新增两个采集序列和两个记录规则序列，班次明细留在库内。采集失败时等读库恢复，不能改用网关或旧班次兜底。若网关已被覆盖，先停止旧任务继续重推，核对已提交结果，再由有序发布者按原完成时间恢复正确分组。两路抓取和数据库取时、读取明细之间都可能有延迟，业务放行前应查原账。

### 复现与核对

2026-12-16，macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、Pushgateway 1.11.4、Prometheus 与 promtool 3.16.0。非 root 用户准备 Python 3 和 pip、curl、tar、shasum 与下载网络。在根目录执行下列命令，或按[上节](#shift-monitor)复用校验过的二进制和驱动。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh --shifts
```

[真实联调](verify_shifts.py)使用两个合成仓的已提交回执、独立只读连接、短进程 PUT 和回环抓取。以下为关键输出，斜线两侧依次是上海和北京。北京先推早班 0，晚班回执提交后先查到 3 再推送。随后上海补交早班 7，北京用早班原成功时间重试 0，两次都覆盖网关。恢复两仓后撤销并恢复读权限，再停网关。最后一项仅检查独立窗口的 HTTP 采集输出。

```text
PASS pushed 0/0; Shanghai reported=1 overdue=1 pending=1; Beijing plan incomplete
PASS Beijing due missing through rollback, no previous zero; commit shows 3 before PUT
PASS late PUT: fresh push 7/0, due 0/3 by shift start despite reversed Shanghai deadlines
PASS ledger SELECT revoked: HTTP 503, coverage unknown, latest still 0/3; grant restores counts
PASS gateway stopped: latest hidden, committed shift counts still available
PASS early receipt 9 counted as reported, due remains 0/3 with gateway down
PASS exporter: no due shift omitted, oversized BIGINT reported without a rounded count
temporary instance removed
```

退出码应为 0。晚到 PUT 时两仓都通过原时效规则，告警为空。差异列按计划仍为 0 和 3。撤销读权限时两仓到期指标都消失，恢复读取后再次可见。下一班已开班但未截止，提前交了 9 单后，上海已报班次数从 2 变为 3，待完成从 1 变为 0，到期班次仍显示 0 单。最后单独用 `2**53 + 1` 验证超大单数留空。未验证多发布者互斥、网关条件写入、动态切窗、生产对账、截止时可见性审计或看板客户端。

[Pushgateway 分组替换](https://github.com/prometheus/pushgateway/blob/v1.11.4/README.md) · [MySQL UTC 时间](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [Prometheus 规则执行顺序](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md) · [向量匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md)

<a id="schedule-handover"></a>

## 排班换了版本，怎么避免旧零单把新班的缺报盖住？

**解决什么业务问题？** 上海早班欠报，晚班旧任务已提前报 0。改班后，晚班开班时间和宽限截止都没变，只有版本变了。只数班次或只看推送，都会漏掉新版的欠报。

**建议怎么使用？** 已经按版本排班、需要持续告警时，从审批侧另发一份窗口清单，让采集端与 MySQL 当前有效计划逐仓比对。值班人按最近到期班次查差异，同时查每仓欠报总数。仅事后核查可直接读[版本账本](../mysql-shipment-shift-coverage/README.md#schedule-cutover)。班次固定的系统可以沿用[静态清单](#shift-monitor)，省去文件交接。

### 接入和恢复

1. 排班和对账服务复用[版本表](../mysql-shipment-shift-coverage/cutover-schema.sql)、[按仓加锁的发布及回执操作](../mysql-shipment-shift-coverage/verify_cutover.py)。切换点之前的早班仍归旧版，切换点同刻的晚班归新版。旧零单留在原版本。Worker 按仓、版本、开班时间重试，已提交的同值重放不增行，异值冲突需查原账。
2. 审批侧发布**全窗口有效班次**，包括未换版的仓和仍有效的旧班。不要从待核验的库反向生成清单。用同目录临时文件写完再替换，见[联调中的 release](verify_handover.py)。无表头 ASCII 文件，每行依次是仓、UTC 开班、UTC 截止、排班版本。时间用 `T` 分隔，不写时区后缀，最多 6 位小数。不要添加行首空格。

3. 在[采集端](shift_exporter.py)调用 `exporter(reader, start, end, schedule_file=manifest)`，参数为 PyMySQL 只读连接配置、UTC 左闭右开窗口和清单的 `Path`。每次抓取先读清单，再用一次[有效计划查询](../mysql-shipment-shift-coverage/cutover.sql)取回班次、截止、版本和回执，查完再比对文件内容。沿用[回环抓取配置](prometheus-shifts.yml)和[按仓规则](shift-rules.yml)。Pushgateway 单独保留上报读数供排障。
4. 两边先后到达时，计划不符仓的班次指标留空，查 `ReconciliationPlanMismatch`。核准版本后补齐落后的一侧，别用旧零补新班。清单丢失、损坏或查询前后内容不同会返回 HTTP 503，整路班次结果暂不可用。修复后下一次稳定抓取重算。抓取和求值各每秒一次，异常持续 2 秒才触发告警。短暂失败可能只在 `up` 上可见。

以下清单仅示意格式，实际窗口采用数据库当前时间前后各两小时。

```text
shanghai,2026-12-16T00:00:00,2026-12-16T00:05:00,1
shanghai,2026-12-16T01:00:00,2026-12-16T01:05:00,2
beijing,2026-12-16T01:00:00,2026-12-16T01:05:00,1
```

### 复现和判读

macOS arm64 非 root 用户，准备 Python 3、pip、curl、tar、shasum 和下载网络。在仓库根目录执行下列命令。[脚本](verify-macos.sh)核对发行包摘要，用临时库、随机回环端口和只读采集连接运行，退出时关闭服务。已有同版程序时可按[静态清单实验](#shift-monitor)复用。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh --handover
```

2026-12-16 在 macOS 26.5 arm64，Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、Pushgateway 1.11.4、Prometheus 和 promtool 3.16.0 上实测。核对以下输出和退出码 0。斜线两侧依次为上海、北京。

```text
PASS manifest replaced during blocked SELECT: HTTP 503, next stable read 200
PASS manifest first: Shanghai hidden, Beijing 3; restore v1, old zero and 1 overdue
PASS ledger first: uncommitted and rolled back v2 invisible; commit hides Shanghai only
PASS same starts and deadlines: v2 due missing, overdue 2, push still 0/3; old retry refused
PASS missing and malformed manifest: HTTP 503; restore v2 without restarting, overdue 2
PASS v2 commit 5 leaves 1 overdue; v1 backfill 7 clears it; due 5/3, pushed 0/3
temporary instance removed
```

[断言](verify_handover.py)先在 MySQL 元数据锁表观察到只读采集连接等待，再替换文件、放锁并检查 HTTP 响应。随后在同一采集进程上用真实 Prometheus 查询和告警接口核对两个交接顺序。可在接入环境对照以下即时查询。

| 查询 | 上海换至 v2 且清单对齐 | v2 晚班提交 5 | 再补 v1 早班 7 |
| --- | --- | --- | --- |
| `shipment_reconcile:shift_count{state="overdue"}` | 2 | 1 | 0 |
| `shipment_reconcile:due_reported` | 0 | 1 | 1 |
| `shipment_reconcile:due_unmatched` | 空 | 5 | 5 |
| `shipment_reconcile:current_unmatched` | 0 | 0 | 0 |

网关值持续为 0，不能替代到期回执。实验以受控审批时间重建两版计划，抓取使用实际数据库时间。只验证同机、单发布者、固定仓库名单和单一窗口。文件与数据库没有跨资源事务，两次读取之间内容改回原值、两侧一起回退或抓取后再改版，都无法靠这次比对识别。看板反映最近一次求值，业务放行前仍须回查账本。未验真实审批、跨日切窗、截止时可见性审计或告警送达。

[MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [文件替换](https://docs.python.org/3.13/library/os.html#os.replace) · [抓取与 up](https://prometheus.io/docs/concepts/jobs_instances/) · [告警规则](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md) · [Pushgateway 分组写入](https://github.com/prometheus/pushgateway/blob/v1.11.4/README.md) · [回到场景](../../docs/scenarios/shipment-reconciliation-freshness.md#schedule-handover)
