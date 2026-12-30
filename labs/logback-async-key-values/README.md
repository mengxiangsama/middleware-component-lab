# Logback 异步发货日志保留记录当时的状态

**这个组件在项目中解决什么问题？** 发货服务用 Logback `AsyncAppender` 把格式化和下游写入交给后台线程。排队期间，原先传入的对象又从 PENDING 变成 SHIPPED。同一条日志的消息可能仍是 PENDING，但用于筛选的结构化字段已成 SHIPPED。查单时会看错状态发生的先后。

**怎么使用？** 在业务线程、记录事件时，从已确定的业务结果取不可变字段，例如状态枚举的 `name()`、运单文本和版本整数。占位符和 `addKeyValue` 用同一份值。不要把可变 DTO、Map 或 StringBuilder 直接交给后台格式化。若要从多个字段构建快照，先在业务事务或对象自身的一致读取边界内取值；浅复制容器不等于冻结内部对象。

1. 加入 `org.slf4j:slf4j-api:2.0.17` 和 `ch.qos.logback:logback-classic:1.5.38`。已有 Spring Boot 日志依赖时先核对实际加载的版本与绑定，不再加入第二套绑定。
2. 在已有 `logback.xml` 里用异步 appender 包一层原输出，给下游 `PatternLayout` 配 `%msg | %kvp | %X{order}%n`。切换前用自己的 encoder 复测，下文另有[原生 JSON 落盘对照](#json-file)。队列丢弃与背压另见[异步队列实验](../logback-async-overload/README.md)。
3. 在发货状态的日志调用点，把同一个不可变快照传给两处：

```java
String status = confirmedState.name();
log.atInfo().addArgument(status).addKeyValue("status", status)
   .log("shipment status {}");
```

如果要表达“已提交”，在成功提交后根据该次写入的结果记日志，不能从稍后被重用的 DTO 回取。需要可靠审计凭证，用落库事件或事务回执，普通日志异步排队并不保证送达。订单号在同线程的 MDC 嵌套问题见[恢复外层编号](../logback-shipment-mdc-nested-scope/README.md)，和本例的可变业务值不同。

## 运行与核对

当前脚本需 JDK 21 或更高、Python 3、curl、sha256sum 或 shasum 和 Maven Central 下载网络，仓库根执行：

```sh
sh labs/logback-async-key-values/verify.sh
```

[完整断言](Verify.java)用闸门让同一个后台 appender 暂停，记录 O42 的日志后，调用线程才改对象为 SHIPPED、MDC 为 O43。放开后台线程后，用真实 PatternLayout 检查。以下保留最初两条结果，当前脚本在中间增加一条只修字段的对照。

```text
unsafe PENDING | status="SHIPPED" | O42
safe PENDING | status="PENDING" | O42
```

2026-12-24，Debian 13 x86_64、OpenJDK 21.0.13.1、SLF4J 2.0.17、Logback 1.5.38。两条都保留 O42，说明不是 MDC 串单；区别是 `%msg` 提前格式化，而 `%kvp` 在下游读取值。仅验证真实异步 appender 与内存输出，不含 Spring、JSON encoder、文件、日志平台、数据库事务和真实交运。

参考 [SLF4J fluent API](https://www.slf4j.org/manual.html#fluent)、[Logback 布局转换词](https://logback.qos.ch/manual/layouts.html)、[AsyncAppender 源码](https://github.com/qos-ch/logback/blob/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/AsyncAppender.java)、[延迟处理准备](https://github.com/qos-ch/logback/blob/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/spi/LoggingEvent.java)及[键值输出源码](https://github.com/qos-ch/logback/blob/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/pattern/KeyValuePairConverter.java)。

<a id="json-file"></a>

## 发货日志按状态查询，如何确认文件里的原参数也正确？

[发货状态检索](../../docs/scenarios/shipment-async-log-state.md#json-file)需要消费 JSON 时，先在采集前核实同一条记录的不同字段。[Verify.java](Verify.java) 用 AsyncAppender 把事件交给带闸门的下游，同时运行原 PatternLayout 和真实 FileAppender。文件使用 Logback 原生 JsonEncoder，显式开启 withFormattedMessage、withArguments 和 withKVPList。message 保留模板，格式化正文看 formattedMessage，状态在 kvpList 数组中。生产只保留检索必要的字段，参数含敏感数据时勿直接输出。

按上节准备依赖，从仓库根运行 [verify.sh](verify.sh)。脚本核对三个 JAR，等后台写完并关闭文件，用 Python 标准库逐行解析临时 JSONL，断言恰有三条且字段逐项匹配，随后清理。

```sh
sh labs/logback-async-key-values/verify.sh
```

2026-12-27，macOS 26.5 arm64、OpenJDK 25、SLF4J 2.0.17、Logback 1.5.38、Python 3.13.7，两次运行的字段输出一致。

```text
JSON unsafe: formatted=PENDING argument=SHIPPED status=SHIPPED order=O42
JSON field-only: formatted=PENDING argument=SHIPPED status=PENDING order=O42
JSON safe: formatted=PENDING argument=PENDING status=PENDING order=O42
```

第二条中，文本布局的正文和状态一致，但 arguments 仍引用改动后的值。第三条才同时固定两处。三个订单编号都保留 O42。闸门只为控制复现时序，实际调用在已确认的业务结果上取值即可。重试可能产生多条日志，不能据此累计发货次数。文件轮转见下节。没有验证断电恢复、采集平台或其他 JSON 编码器。

[JsonEncoder 实现](https://raw.githubusercontent.com/qos-ch/logback/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/encoder/JsonEncoder.java) · [官方编码测试](https://raw.githubusercontent.com/qos-ch/logback/v_1.5.38/logback-classic/src/test/java/ch/qos/logback/classic/encoder/JsonEncoderTest.java) · [SLF4J 事件构建接口](https://raw.githubusercontent.com/qos-ch/slf4j/v_2.0.17/slf4j-api/src/main/java/org/slf4j/spi/LoggingEventBuilder.java)

<a id="window"></a>

## 发货状态缺行时怎样核对轮转前后的记录？

[发货排查](../../docs/scenarios/shipment-async-log-state.md#window)若只读活动文件，会把已经归档的两条日志误判为丢失。先保留同一批输入的单文件基准，只在隔离实验中双写。

沿用上节依赖和命令。运行 `sh labs/logback-async-key-values/verify.sh`。[Verify.java](Verify.java) 在异步下游为 RollingFileAppender 单独配置相同的 JsonEncoder，FixedWindowRollingPolicy 只留编号 1 和 2，SizeBasedTriggeringPolicy 在写入前检查已有长度。实验设 1 字节和零检查间隔，让第二、三次写入各触发一次轮转，避免依赖等待时间。生产按容量和保留期选策略，勿照搬该阈值。

[verify.sh](verify.sh) 等关闭后核对目录恰有三个文件，每个必须只有一行，解析后的 JSON 对象必须与基准对应行完全一致。最早的 unsafe 被移到 history.2.jsonl，field-only 在 history.1.jsonl，safe 在 active.jsonl。再轮转可能淘汰最旧文件。这里用三种不同模板区分输入，真实重试需要稳定事件标识。

2026-12-27，macOS 26.5 arm64、OpenJDK 25、SLF4J 2.0.17、Logback 1.5.38、Python 3.13.7，两次末行均为

    O42 active=1 archived=2 total=3 order=unsafe,field-only,safe

只验证单进程正常关闭、两次轮转和字段保真。未测多进程共写、采集重放、窗口淘汰或崩溃恢复。

[轮转实现](https://raw.githubusercontent.com/qos-ch/logback/v_1.5.38/logback-core/src/main/java/ch/qos/logback/core/rolling/RollingFileAppender.java) · [大小检查](https://raw.githubusercontent.com/qos-ch/logback/v_1.5.38/logback-core/src/main/java/ch/qos/logback/core/rolling/SizeBasedTriggeringPolicy.java) · [固定窗口](https://raw.githubusercontent.com/qos-ch/logback/v_1.5.38/logback-core/src/main/java/ch/qos/logback/core/rolling/FixedWindowRollingPolicy.java) · [官方测试](https://raw.githubusercontent.com/qos-ch/logback/v_1.5.38/logback-core/src/test/java/ch/qos/logback/core/rolling/SizeBasedRollingTest.java)

<a id="replay"></a>
## 发货日志重投后，如何保留不同事件并隔离状态冲突？

**解决什么业务问题？** O42 的 E1、E2 都是 PENDING，E3 是 SHIPPED。轮转文件重读一遍应仍有三个事件。若另一份 E3 写成 PENDING，应列出两个版本的内容供复核，避免按最后一行判定已发货。

**建议怎么使用？** 单一来源、稳定事件编号、能装入内存的封闭批次，使用 Python 标准库[离线核对](reconcile.py)。只排查漏文件可先看[轮转窗口](#window)。需要连续消费去重时另需持久记录与消费进度。

1. 在发货服务记录状态前，把同一业务事实的订单号、稳定事件号和正整数版本写入 [MDC](https://logback.qos.ch/manual/mdc.html) 的 order、event、version，结束后恢复原上下文。重试复用原事件号。沿用上文 [JSON 输出](#json-file)，模板固定为 shipment {}，状态参数和键值使用同一不可变字符串。示例只支持 PENDING 与 SHIPPED。
2. 在报表任务读取已经关闭的完整文件快照，传入 Path 列表。按事件号汇总订单、版本和状态，忽略日志时间与线程。冲突集合里保留各个不同取值。下例在实验目录导入，paths 由调用方提供。

~~~python
from reconcile import reconcile

accepted, conflicts = reconcile(paths)
shipped_events = sum(status == "SHIPPED" for _, _, status in accepted.values())
~~~

3. 缺字段、坏行或同一行状态不一致时中止，保留旧报表，修复输入后全批重算并替换。禁止把重算值再次累加。复核冲突时按事件号回查业务版本，不因日志冲突重发货。计数单位是事件，同一订单可出现多次。缺失的整个事件要靠独立业务清单发现。

仓库根执行 `sh labs/logback-async-key-values/verify.sh`，依赖沿用上节。[Java 示例](Verify.java)两次独立写出轮转文件，[测试](verify_replay.py)重复读取并交换输入顺序。2026-12-31，macOS 26.5 arm64、OpenJDK 25、SLF4J 2.0.17、Logback 1.5.38、Python 3.13.7。两轮末尾均为

~~~text
O42 replay: 6 rows -> 3 events, PENDING=2 SHIPPED=1
O42 conflict: accepted=E1,E2 review=E3 SHIPPED=0 both orders
~~~

另验旧格式缺事件标识时拒绝整批。实测本机异步写盘、固定窗口轮转和离线读取，事件为合成数据。未接远程采集器，未验跨批去重、报表发布、归档过期恢复或真实交运。

<a id="history"></a>
## 迟到冲突撤回已发货计数，重启后怎样避免再算一次？

**解决什么业务问题？** 两次导入间进程已退出。E3 首次为 SHIPPED，后来同一版本又出现 PENDING。应从已发货事件数中扣除 E3，同时保留两个取值。再收到原文件也不能把它恢复成已发货。

**建议怎么使用？** 已有[单批核对](#replay)且需要保留跨批结果时，在离线报表任务中为每个来源和统计范围使用一个独立本地库。串行写入，单个文件能放入内存。只跑一次可直接用原内存方案。

在实验目录导入 [history.py](history.py)，db_path 指向专用文件，paths 为已关闭的日志文件 Path 列表。沿用 [reconcile.py](reconcile.py) 的字段和校验规则。

~~~python
import duckdb
from history import ingest, report

with duckdb.connect(db_path) as db:
    ingest(db, paths)
    rows = report(db)
    shipped = sum(not disputed and status == "SHIPPED"
                  for _, _, _, status, disputed in rows)
    review = {row[0] for row in rows if row[-1]}
~~~

- 用事件号、订单号、版本、状态组成主键，[完全相同的内容跳过](https://duckdb.org/docs/1.4/sql/statements/insert.html)。同号多种内容全部保留。report 按事件号统计不同内容数量，超过一种则整组进入复核。用记录中的业务版本查事实库，不能凭重投次数裁决。
- 所有输入文件共用[一次事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html)。坏行导致整批回滚，修复后原批重跑。提交后丢回执也可重跑。查询失败时重新读取全量结果，禁止把新统计继续累加到旧报表。历史明细删除或备份回退可能让冲突消失。
- 在仓库根用独立 Python 环境执行。保留原脚本默认行为，显式开启跨批实验。

~~~sh
python3 -m pip install duckdb==1.4.4
LAB_LOG_HISTORY=1 sh labs/logback-async-key-values/verify.sh
~~~

2026-12-31，macOS 26.5 arm64、OpenJDK 25、SLF4J 2.0.17、Logback 1.5.38、Python 3.13.7、DuckDB 1.4.4。[验证脚本](verify_history.py)由四个先后退出的 Python 进程读取真实轮转文件和同一个临时数据库，两轮输出一致：

~~~text
restart + reverse replay + failed batch: accepted=3 shipped=1
late conflict + original replay: accepted=2 shipped=0 review=E3 variants=2
~~~

先导入三事件并倒序重读。下一批先写入矛盾记录，再读缺事件号的文件，失败后重开库仍有三个有效事件。重试正确输入后仅剩 E1、E2 有效。脚本退出清理测试库。未测跨机器并发、远程采集、报表替换发布、过期归档恢复或人工裁决。
