# Python jsonschema：扫码回执必须带合法时区

**解决什么问题：**多仓扫描时间用于对账。重复上报另见[持久收件](#scan-replay)。没有时区的时间不能可靠换算，2 月 30 日不能按成功入库。Schema 写了 `format: date-time` 不等于 Python 在执行校验。即使传入 `FormatChecker()`，缺少相应的可选检查依赖也可能放过坏数据。

**怎么使用：**用带 RFC 3339 依赖的校验器，在应用启动时确认一条已知坏时间确实被拒。[原始回执](#raw-scan)先检查重复字段，解码后执行 `iter_errors()`；有错误就返回字段路径，全部通过才提交给业务发布入口。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/jsonschema-shipment-timestamp/requirements.txt
.venv/bin/python -B labs/jsonschema-shipment-timestamp/verify.py
```

1. [契约](scan.schema.json)同时声明字段类型与 `format`；[脚本](verify.py)启动时检查 Schema 和坏时间，不把检查依赖缺失当成正常。
2. 带 `+08:00` 的时间及文本单号 `000021` 原样入列；缺时区、无效日期、错误偏移和数值类型均不入列。
3. 对照仅装 `jsonschema==4.26.0` 的干净虚拟环境：初始化会主动退出 2。用清单补齐 `rfc3339-validator==0.1.4` 后重跑，期望 `queue=1`。这对照假设环境确实未通过其他包安装该格式支持。

Debian 13 / Python 3.12.16 / jsonschema 4.26.0 实测。发布例程的接收端是进程内列表，不验证消息队列、去重或数据库。格式校验不是业务时间范围判断；是否允许迟到或未来扫码，另写规则。

[JSON Schema 2020-12 验证规范](https://json-schema.org/draft/2020-12/json-schema-validation#name-implementation-requirements) · [jsonschema 4.26.0 官方文档](https://python-jsonschema.readthedocs.io/en/v4.26.0/validate/#validating-formats) · [格式检查源码](https://github.com/python-jsonschema/jsonschema/blob/v4.26.0/jsonschema/_format.py)

<a id="raw-scan"></a>

## 字段尾换行为什么也能通过？

[扫码回执场景](../../docs/scenarios/shipment-scan-admission.md)中，旧版六位数字正则的末尾锚点可匹配最后一个换行之前的位置，日期格式检查也放过了尾换行。现在[契约](scan.schema.json)限制单号长度，时间仅允许不含空白的可打印 ASCII，并继续检查日期时间格式。文档外层的换行仍可用。

在独立虚拟环境，从仓库根按以下命令运行[回归](verify.py)。接入时给 admit_json 传严格解码后的原文，不要先做字典转换。解析错误或重复键返回 invalid_json_or_duplicate，字段错误返回规则和字段路径。

```sh
python3 -m pip install -r labs/jsonschema-shipment-timestamp/requirements.txt
python3 -B labs/jsonschema-shipment-timestamp/verify.py
```

2026-12-27，macOS 26.5 arm64、Python 3.13.7、jsonschema 4.26.0、rfc3339-validator 0.1.4。两轮均拒绝六种字段空白、六种同名键写法（含转义和顺序交换）、破损 JSON 与空根值。原三项坏时间和错误类型回归通过。另在隔离进程屏蔽时间检查模块，启动拒绝并退出 2。未测重复投递与并发入库。

```text
field whitespace=6 duplicate keys=6 malformed/root=2 blocked; corrected=1
queue=1 tracking=000021 timestamp=2026-12-07T18:30:00+08:00
```

[Python JSON 解码](https://docs.python.org/3.13/library/json.html) · [jsonschema 规则实现](https://raw.githubusercontent.com/python-jsonschema/jsonschema/v4.26.0/jsonschema/_keywords.py)

<a id="scan-replay"></a>

## 重传去重与待发记录如何一起提交？

[扫码回执场景](../../docs/scenarios/shipment-scan-admission.md#scan-replay)中，先用 [SCHEMA](receipts.py) 初始化空库。每个工作线程独立打开同一文件，设置 isolation_level=None、timeout=4 和 PRAGMA foreign_keys=ON。用空闲连接调用 record。调用前不要再调用 admit_json 写列表。来源必须能区分独立发号设备，事件号须跨重试保持不变，新动作不得复用旧号。

```python
from receipts import record

body = '{"tracking":"000021","scannedAt":"2026-12-07T18:30:00+08:00"}'
result = record(db, "east", "001", body)
```

BEGIN IMMEDIATE 后查原始字段，再决定重放、冲突或新增。outbox 只存键，发布时需关联不可变的 scan 行。按来源与事件号保留原记录覆盖重试周期。[发布和消费重试](#scan-relay)另测。接收成功不代表消息已送达，消费者也需按同一键去重。

从仓库根在独立虚拟环境运行[文件库测试](verify_receipts.py)。

```sh
python3 -m pip install -r labs/jsonschema-shipment-timestamp/requirements.txt
python3 -B labs/jsonschema-shipment-timestamp/verify.py
python3 -B labs/jsonschema-shipment-timestamp/verify_receipts.py
```

2026-12-27，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、jsonschema 4.26.0、rfc3339-validator 0.1.4。两轮及额外 20 次文件库竞争均通过。两个连接同时提交 east/001，重开连接调整字段顺序重放。改号或改时间被拒。临时触发器中止 east/002 的待发写入，核对两表均无 002。重开后补交 002，再接收 west/001，两表键相同，外键检查无异常。未测断电、跨库或消息代理。

```text
concurrent stored=1 replay=1; reopened replay; conflicts=2 invalid=2
rollback=1/1; retry and independent scans=3/3; memory queue=0
```

[SQLite 事务](https://sqlite.org/lang_transaction.html) · [上游锁测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/lock.test) · [Python SQLite 示例](https://docs.python.org/3.13/library/sqlite3.html)

<a id="scan-relay"></a>

## 发布确认和消费确认之间失败，报表怎么恢复？

[扫码报表](../../docs/scenarios/shipment-scan-admission.md#scan-relay)沿用原收件库。[relay.py](relay.py) 的 publish 在事务外发布，只有返回非空键才用自动提交连接调用 confirm。报表库单独执行 REPORT 建表，消费端调用 count_once 后再 ack_sync。以 counted 的行数为准。扫码记录和消费明细需覆盖整个重放周期。

在独立 Python 虚拟环境从仓库根运行。准备 [NATS Server 2.11.8](https://github.com/nats-io/nats-server/releases/tag/v2.11.8) 可执行文件，最后一个参数可替换为其路径。[脚本](verify_relay.py)自行启动回环随机端口和临时文件流，无需连接已有服务。

```sh
python3 -m pip install -r labs/jsonschema-shipment-timestamp/requirements.txt nats-py==2.13.1
python3 -B labs/jsonschema-shipment-timestamp/verify_relay.py nats-server
```

2026-12-27，macOS 26.5 arm64、Python 3.13.7、jsonschema 4.26.0、SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1。两轮均得到以下输出。

```text
PubAck before local confirm: stored=2 stream=3 pending=0
deliveries=4 counted=2 conflict rejected; unacked=0
```

同一运单有 001、002 两次扫码。第一次收到发布确认后故意跳过本地删除，重开源库再投。首次消费提交后故意不确认，audit 订阅等待 1 秒后收到同序号第二次交付。两次重复都未新增报表行，002 仍被记录。另在消费函数直接注入同键异号，原值不变。未实际杀进程，未测试代理重启、流过期、并发投递器或异常隔离。单条待确认限制用于复现，不是吞吐建议。

[JetStream 示例](https://raw.githubusercontent.com/nats-io/nats.py/v2.13.1/nats/examples/jetstream.py) · [发布与订阅](https://raw.githubusercontent.com/nats-io/nats.py/v2.13.1/nats/src/nats/js/client.py) · [确认实现](https://raw.githubusercontent.com/nats-io/nats.py/v2.13.1/nats/src/nats/aio/msg.py) · [SQLite 事务](https://sqlite.org/lang_transaction.html)

<a id="scan-quarantine"></a>

## 坏扫码堵住单条待确认的订阅，怎样继续统计？

接续[上面的安装和运行命令](#scan-relay)，同一脚本继续发布截断 JSON、001 的冲突运单和有效的 003。报表允许独立计数时，使用 [consume](relay.py) 的隔离分支。SQLite 连接使用 isolation_level=None，已有库需先部署 REPORT 中新增的 quarantine 表。正常事件按来源和事件号去重。异常按流名与序号保存原因和原始字节，写入提交并核对后才允许确认。重发产生新序号，会留下独立证据。每个流生命周期使用独立隔离表或增加实例标识，重建同名流不可直接复用旧键。

2026-12-27，环境与上节一致，以下是[两次独立运行](verify_relay.py)均出现的追加输出。

```text
storage failed: blocked=2; invalid deliveries=3 quarantine=2 counted=3 unacked=0
```

1. 临时触发器拒绝首次隔离 INSERT，表为空，代理显示 1 条未确认、2 条待投递。数据库错误向上传递，调用方保留消息。生产中应退避、告警并在流保留期与投递次数耗尽前恢复。
2. 重开连接移除临时故障。第二次交付已写入，故意不确认。再次重开仍有一行，第三次交付核对相同原文后确认。
3. 脚本在退出清理前用 `SELECT seq,reason,body FROM quarantine ORDER BY seq` 核对 4 为 invalid、5 为 conflict 及两份原文。001 仍指向 000021，003 已入账，订阅待投和未确认均为零。

隔离原文需限制访问和保留期。按来源对账后再决定是否纠正，不自动覆盖历史或换号重放。未模拟磁盘耗尽、并发消费者、人工修复或告警系统。
