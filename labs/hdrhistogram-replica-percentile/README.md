# HdrHistogram：跨实例延迟 P95 要合并分布，不要平均 P95

## 解决什么问题，怎么使用

报价服务一个实例处理 1000 笔 10 ms 的请求，另一个只处理 10 笔 500 ms。平均两个实例的 P95 得 255 ms，既不代表整站请求，也掩盖少量慢请求的分布。把同一时间窗、同一单位的直方图合并，再求全量百分位。

发货要求 95% 的调用不超过 250 毫秒时，另看[阈值同桶、分仓重报和补报](#hdr-threshold)。接收进程可能中途退出时，见[按原件持久去重](#durable-inbox)。

准备 JDK 21、curl、`sha256sum` 或 `shasum` 及 Maven Central 网络。在仓库根目录运行。

```sh
sh labs/hdrhistogram-replica-percentile/verify.sh
```

脚本临时下载 HdrHistogram 2.2.1；真实执行计数、压缩编码、解码、合并和百分位，退出清理 JAR。

## 在哪里接入

1. 每个实例按同一个观测窗口记录真实请求耗时，约定单位和分辨精度。测试用毫秒以及 3 位有效数字。实际估算带宽与精度前，应确定最高追踪值；监控同一 URL 或业务范围时不要混用不同指标。
2. 上报直方图而不是仅上报 P95 数字。可使用 `encodeIntoCompressedByteBuffer` 传输，聚合端用指定格式解码，并用同单位直方图的 `add` 合并；要避免同一实例、同一窗口重复加入。
3. 从合并的样本数、P95、P99.9 和慢请求计数一起判断。按请求的总体分布不是按实例公平平均；没有数据或缺实例时单独呈现采集覆盖，不把未报数据当作零延迟。

## 如何核对

| 指标 | 实际结果 |
| --- | --- |
| 两实例单独 P95 的平均值（错误对照） | 255 ms |
| 1010 条合并分布的 P95 | 10 ms |
| 合并后的 P99.9 和 500 ms 请求数 | 500 ms、10 条 |

这里只有合成耗时和 Java 编码缓冲，未跑真实流量、指标收集网络、Prometheus 或负载压测，不校正在压测中漏掉的采样。

[HdrHistogram 官方仓库](https://github.com/HdrHistogram/HdrHistogram) · [官方 2.2.1 Release](https://github.com/HdrHistogram/HdrHistogram/releases/tag/HdrHistogram-2.2.1) · [AbstractHistogram API](https://www.javadoc.io/doc/org.hdrhistogram/HdrHistogram/2.2.1/org/HdrHistogram/AbstractHistogram.html)

<a id="hdr-threshold"></a>
## 发货调用刚好卡在 250 毫秒，怎么判定是否达到 95%？

**解决什么业务问题？** 西仓有 93 次耗时 10 毫秒，另有 1 次正好 250 毫秒。东仓 5 次耗时 500 毫秒，剩下 1 次只比限时多 1 微秒。全队实际只有 94 次达标。若从合并后的直方图直接数到 250 毫秒，会多算东仓那一次。

**建议怎么使用？** 发货客户端在每次尝试结束时，用原始纳秒值判断是否达标，另存直方图看分布。每分钟收齐约定的进程后再判全队。若只要这一条达标率，保留原值比较所得的达标数和总数即可，省去直方图。已有 Prometheus 时，参见[在线抓取、共同阈值与名单核对](../../docs/scenarios/shipment-latency-slo.md)。

### 为什么不能从 P95 倒推达标数

[HdrHistogram 2.2.1 的范围计数](https://github.com/HdrHistogram/HdrHistogram/blob/HdrHistogram-2.2.1/src/main/java/org/HdrHistogram/AbstractHistogram.java)会把上限扩展至该等价范围的最高值。本例用微秒、3 位有效数字，250000 与 250001 都在 249984 至 250111 之间。把东仓那一次改为刚好达标，分布和 P95 不变，业务判断却要翻转。

| 东仓临界耗时 | 按桶数到 250000 微秒 | 合并 P95（微秒） | 原值计数与结论 |
| --- | --- | --- | --- |
| 250001 微秒 | 95 | 250111 | 94/100，`MISSED` |
| 250000 微秒 | 95 | 250111 | 95/100，`MET` |

### 怎样接入

1. 按发货渠道隔离采集和汇总。上游按完成时间分配 UTC 分钟编号，进程标识包含启动代次。用单调时钟测量持续时间，成功、失败和本地超时各记一次尝试，重试另算。保证同一尝试只回调一次，重复上报的去重粒度是整份报告。
2. 在 [ShipmentWindow.java](ShipmentWindow.java) 的 `Sampler.recordNanos` 中用原值比较 250000000 纳秒，同时向上取整到微秒写入直方图。采集与 `seal()` 共用锁。先等该分钟回调完成再封窗，封窗后禁止写入。负值或超过 60 秒会抛错并阻止这一份封窗。遇到超量程先统一扩大范围，再从可信明细重算，不能只删除慢请求。
3. 由独立的接单名单构造 `ShipmentWindow`。每个成员即使空闲也要封窗。重试复用同一份 `Batch`，由 [Verify.java](Verify.java) 压缩和解码。汇总端同步执行 `accept`，拒绝其他分钟和非成员。同一成员相同计数及相同压缩字节只加入一次。不同内容使整窗进入 `CONFLICT`，后续重传也不能消掉冲突。
4. 先读 `result().status()`。缺报为 `MISSING`，收齐且总量为零才是 `NO_TRAFFIC`。这两种和冲突都不展示数值，返回的零仅作占位。只有 `MET` 和 `MISSED` 可展示达标数、总数与 P95。失败笔数不超过总数整除 20 才满足 95%，这里的失败仅指超时长。别用取整后的百分比或 `bucketEstimate` 判定。
5. 缺报时补同一分钟的原批次。冲突时撤回旧结论，查清来源后用完整可信批次新建汇总器重放，无需重发业务请求。若外部结果已发布，需要能按窗口更正，或等约定的迟报期限再定稿。

### 复现与证据

准备 JDK 21、`sha256sum` 或 `shasum`。从仓库根目录执行。默认用 curl 从 Maven Central 下载并核对 `org.hdrhistogram:HdrHistogram:2.2.1`，也可用 `LAB_HDR_JAR` 指定同版本原始 JAR 的路径。临时副本与编译输出随脚本退出清理。

```sh
sh labs/hdrhistogram-replica-percentile/verify.sh --threshold
```

[脚本](verify.sh)先回归报价 P95（平均 255 毫秒、合并 10 毫秒），再运行 [VerifyThreshold.java](VerifyThreshold.java)。核对输出中的 `MISSING`、`MISSED, within=94, total=100`、`CONFLICT` 和 `MET, within=95, total=100`。两次 `bucketEstimate=95`。最后应见 `MET withdrawn` 和 `18/19 MISSED OK`，后一组有一次仅超出 1 纳秒。

2026-12-22 在 macOS 26.5 arm64、OpenJDK 21.0.5、HdrHistogram 2.2.1 实测。两个线程同时提交西仓，东仓迟报后重复提交，总数仍为 100。还验证了同桶计数冲突、重建后分布改变导致撤回、空窗、错代次、错分钟、非法耗时和封窗后写入。在线下载和本地 JAR 均通过。

同一 JVM 内用合成耗时和真实直方图完成压缩、合并与判定。只接收本例生成的可信对象。没有验证跨机传输、进程重启后持久去重、名单来源、逐笔完整性、外部看板撤回或生产发货。没有原值计数和明细时，历史分布不能还原这个临界答案。

<a id="durable-inbox"></a>
## 接收者提交后就退出了，同一分钟的发货耗时还能再投吗？

**解决什么业务问题？** 西仓交了 94 次调用的报告。东仓另有 6 次，全都超过 250 毫秒。东仓没等到汇总端回执就重投，如果又加一遍，全队分母就从 100 变成 106。如果怕重复而不再投，提交前退出时就会永远缺报。

**建议怎么使用？** 让所有接收进程共享一个 PostgreSQL 主库。发送端按原批次重试，接收者提交后才确认，看板从已提交的报告重建分布。只需一个 JVM 且原件齐全、随时可以重放时，前面的[内存方案](#hdr-threshold)更简单。只看滚动趋势可用 [Prometheus 的共同计数器](../../docs/scenarios/shipment-latency-slo.md#mixed-histogram-threshold)。有重复接收和事后核查要求时，才值得为每个成员保留压缩分布。

### 哪些内容必须保持不变

1. 接单系统先在[分钟名单表](inbox.sql)用 `register` 登记渠道、UTC 分钟编号和所有应报进程的代次。单独提交。名单相同可以重试，换掉一个名字即使人数不变也拒绝。禁止从第一份收到的报告推导应报成员。示例名单为 `west-7` 和 `east-4`，空闲也要报一份空分布。
2. 按[原采样逻辑](ShipmentWindow.java)在客户端计时。保留渠道、分钟、进程代次、原始耗时不超过 250000000 纳秒的次数，以及封窗时生成的压缩字节。渠道由接收入口选定，须另行核实渠道归属。`Batch` 中没有渠道，不能从直方图推断。只恢复本协议产生的可信数据。使用相同范围、单位、精度和编码版本，重试要发原件，重新压缩得到的另一串字节会被视作冲突。
3. 在[接收事务](ShipmentInbox.java)中调用 `append`。报告表的主键是渠道、分钟和来源代次。接收端进程号、重试序号都不参与。下面假设 `db` 是新借出的主库连接，`sealed` 是原封窗批次。

```java
var inbox = new ShipmentInbox("carrier", 30_000_000L);
db.setTransactionIsolation(java.sql.Connection.TRANSACTION_READ_COMMITTED);
db.setAutoCommit(false);
ShipmentInbox.Receipt receipt;
try {
    receipt = inbox.append(db, sealed);
    db.commit();
} catch (java.sql.SQLException | RuntimeException ex) {
    try { db.rollback(); } catch (java.sql.SQLException cause) { ex.addSuppressed(cause); }
    throw ex;
}
// 提交成功后再把 receipt 交给上游。CONFLICT 要触发核查。
```

| 接收结果 | 要做什么 |
| --- | --- |
| `STORED` | 原件首次落库。只确认这一个来源，不能据此发布全队指标 |
| `DUPLICATE` | 此键已有完全相同的达标数和压缩字节，复用原结果 |
| `CONFLICT` | 保存首份异值与原件，**提交**再隔离。后续同键报告仍返回冲突，不覆盖首份证据。若回滚了这次写入，另一连接仍可读到旧结论 |
| 连接中断或提交结果未知 | 弃用故障连接，用新连接重投同一报告。拒收的名单、分钟和来源错误要先排查。不要重发实际交运请求 |

并发写同一键时，用 `INSERT … ON CONFLICT DO NOTHING` 等待在先事务。若对方回滚，等待者可以插入。若影响行数为零，另发一条 `SELECT … FOR UPDATE` 检查原件和冲突。读已提交下，第二条语句能取得等待结束后的新快照。不要在插入那条语句里假设一定能读到竞争者的记录。批量接入需另定锁顺序、等待上限和整笔事务重试策略。

### 怎样读回和核查

看板用独立连接调用 `inbox.read(db)`。一次左连接读取名单和报告，重新交给原来的 `ShipmentWindow`，避免在两个查询之间拼出不同时间的结果。未知窗口报错。名单缺员为 `MISSING`，全员零笔为 `NO_TRAFFIC`，发现异值为 `CONFLICT`。这些状态下不要展示占位零。只有 `MET` 或 `MISSED` 展示分子、分母和 P95。单个来源的回执不代表整个窗口的状态。

在自己的测试库可用下面的语句查缺报来源和首份冲突。脚本使用一次性数据库，由[断言](VerifyInbox.java)在退出前核对实际行数、两个版本的计数和字节关系。

```sql
SELECT m.channel, m.minute_id, x.source_id, r.within_limit, r.other_within,
       CASE WHEN r.source_id IS NULL THEN 'MISSING'
            WHEN r.other_payload IS NOT NULL THEN 'CONFLICT'
            ELSE 'RECEIVED' END AS receipt
FROM shipment_minute m CROSS JOIN LATERAL unnest(m.sources) x(source_id)
LEFT JOIN shipment_report r
  ON r.channel = m.channel AND r.minute_id = m.minute_id AND r.source_id = x.source_id
ORDER BY 1, 2, 3;
```

补交只补缺失的原件。已冲突的分钟保留两份证据，核对原始明细后再用独立修订版重建，另行撤回已外发的错误结果。示例没有自动仲裁、解锁或外部通知。不要删除冲突行来重试。保留期必须覆盖可能重投和更正的时间，不能清除后又用同一身份接收旧请求。

### 运行与证据

在仓库根目录运行。准备非 root 账号、JDK 21、Python 3.11+、curl、unzip、能解 xz 的 tar 和 sha256sum 或 shasum。[脚本](verify.sh)从 Maven Central 获取并校验 HdrHistogram 2.2.1、pgJDBC 42.7.14、Zonky PostgreSQL 17.8.0 平台包。也可以同时设置 `LAB_HDR_JAR`、`LAB_JDBC_JAR`、`LAB_PG_JAR` 指向这三个原始 JAR。无需已有数据库。

```sh
sh labs/hdrhistogram-replica-percentile/verify.sh --inbox
```

[启动脚本](run_inbox.py)使用新目录、随机回环端口和独立临时数据库。先回归分位合并和内存阈值判定，再分别启动接收 JVM。三个断点用 `Runtime.halt` 在提交前、提交后尚未回复、冲突证据已提交时退出，对应退出码 71、72、73。并发组先观察到 PostgreSQL 中的真实阻塞，才决定提交或回滚在先事务。

**2026-12-23 实测**　macOS 26.5 arm64、OpenJDK 21.0.5、Python 3.13.7。在线下载与使用预取包运行均通过。以下为省略临时端口和进程号的关键输出。

```text
INBOX PostgreSQL 17.8 pgJDBC 42.7.14
INBOX rejected wrong roster, generation, minute and unregistered channel
INBOX exit before commit -> STORED on retry, east MISSING
INBOX exit after commit before reply -> DUPLICATE, MISSED 94/100
INBOX rolled-back conflict leaves other channel MET 95/100, next minute NO_TRAFFIC
INBOX commit conflict then exit -> MET withdrawn on reopen
INBOX identical blocked, commit -> DUPLICATE, MISSED
INBOX aborted blocked, rollback -> STORED, MISSED
INBOX same-bucket blocked, commit -> CONFLICT, CONFLICT
INBOX restart: 12 source rows, 2 conflicts retained, original MISSED 94/100
```

最终六个渠道与分钟组合各两行，共 12 行。两行各保存一份冲突。一个是东仓原值达标数从 0 变 1，压缩字节相同。另一个是达标数都为 1，分布不同。原渠道仍为 94/100，下一分钟全员报空。接收者退出期间数据库始终在线，重启后验证的是应用进程重新连接同一主库。

只使用合成耗时和本机真实 JVM、数据库进程。未验证跨机接管、数据库宕机或回档、生产名单、发送端磁盘恢复、真实消息系统、对外看板更正与高负载。按报告去重无法识别两份不同来源重复记录的同一次发货尝试。涉及履约的重复写入请看[发货任务恢复](../../docs/scenarios/shipment-task-lease-recovery.md#worker-exit)。

参考 [HdrHistogram 2.2.1 源码](https://raw.githubusercontent.com/HdrHistogram/HdrHistogram/HdrHistogram-2.2.1/src/main/java/org/HdrHistogram/AbstractHistogram.java)、[PostgreSQL 17 插入冲突处理](https://www.postgresql.org/docs/17/sql-insert.html)、[读已提交的快照](https://www.postgresql.org/docs/17/transaction-iso.html)、[PostgreSQL 17 并发插入测试](https://raw.githubusercontent.com/postgres/postgres/REL_17_STABLE/src/test/isolation/specs/insert-conflict-do-nothing.spec)、[pgJDBC 二进制示例](https://jdbc.postgresql.org/documentation/binary-data/)、[pgJDBC 42.7.14](https://raw.githubusercontent.com/pgjdbc/pgjdbc/REL42.7.14/pgjdbc/src/main/java/org/postgresql/jdbc/PgPreparedStatement.java)、[测试发行包](https://github.com/zonkyio/embedded-postgres-binaries)。
