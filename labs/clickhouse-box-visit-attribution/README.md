# ClickHouse 按已付款订单核对最近一次箱子详情访问

## 解决什么业务问题？

实付 ¥36 不能直接除以箱子页面访问量来推断转化。同一个人可能点击两次，也可能只有别的箱子的访问、匿名访问或付款后才进入详情。预期每个已付款订单只记一次，把能解释的订单按入口归因，其他订单保留金额和未确定的原因。

## 建议怎么使用？

1. **先做可信输入。** 实付源提供一笔已确认付款对应的一行订单事实、稳定订单号及真实付费毫秒；访问源提供可信店铺 ID、箱子 ID、登录会员 ID、时间和入口。示例假设每单一个箱子；多箱子单先确立分摊后的订单行业务键与金额，别把整单金额复制到每行。未知身份不能与游客设备、昵称或默认 ID 直接合并。
2. **在 ClickHouse 建归因输出。** 按北京时间付费日期选半开区间 `[from_ms,to_ms)`，详情事件再向前多读 30 分钟。用店铺、箱子、会员三个范围匹配，按事件毫秒做 `ASOF LEFT JOIN` 取最近不晚于付款的访问。只纳入采集定义为「详情」的访问；同一毫秒重复上报同入口折成一条，时间相同但入口冲突不猜哪个先到。
3. **不凭同毫秒猜先后。** 若访问与付款同毫秒，无可信因果序号则标为待判断，不退回更老访问来凑一笔。相差正好 30 分钟计入窗口；付款后的访问不计。没有命中只代表已扫描的合格输入中匹配不到，不是证明消费者没看过；`out_of_window` 只用来标明本次扫描中找到了更早记录。待明确来源不放入某入口的成交金额，但仍计入总实付。
4. **把归因结果接到订单粒度看板。** 发布前核对总笔数/金额与支付源相同，再按 `result, credited_entry` 聚合笔数和金额。补报会改变同笔归因但不改付款额，固定口径的历史看板要保存来源水位和报告版本；例子只是重跑结果，不实现采集封账、快照发布或退款净额。

没有共同身份或采集覆盖尚未确认时，先分开展示访问和实付，标缺口，不产出转换分母。若入口已经作为可信引用随订单落库，可直接按订单的入口快照汇总；占位来源和缺失引用需要单列。最近一次详情仅是一条归因规则，不等于因果转化，也不意味着每次详情只能归因一笔付款。

## 运行与核对

Linux x86_64，Python 3、curl、tar、sha512sum。脚本下载并校验官方 ClickHouse 22.8.5.29，启动本地临时服务，退出移除临时数据。

```sh
sh labs/clickhouse-box-visit-attribution/verify.sh
```

[参数化 SQL](attribution.sql) · [输入夹具和实测断言](verify_attribution.py) · [运行脚本](verify.sh)。2026-12-16，在 OpenAI 托管 Linux x86_64、CPython 3.12.16、真实 ClickHouse 22.8.5.29 单节点 HTTP 上核验：

| 业务对照 | 结果 |
| --- | --- |
| 箱子订单 101 对照普通多行 JOIN | 原实付 100 分被重复计为 300 分；归因后仍一单 100 分，跨北京时间午夜可关联前一天详情 |
| 当天实付与归因 | 8 单总计 3,600 分不变，3 单可归因共 1,600 分；次日边界订单不混入 |
| 同毫秒付款与访问、不同入口同时上报、跨店/箱、游客、晚于付款、窗口边界 | 无先后证据时不分配，匿名不连，30 分钟正好计入、超出 1 ms 不计，未来访问不会覆盖已知过去访问 |
| 后补更近的合格访问与重复投递 | 101 从搜索归到首页，钱和笔数不变；同入口重复投递结果不变 |

只有合成数据；未接实际订单、真实埋点、Quick BI、集群或性能压测。付款与曝光系统的身份关联、时间同步和事件覆盖均需另外验证。

参考：[ClickHouse ASOF JOIN](https://clickhouse.com/docs/sql-reference/statements/select/join#asof-join-usage)、[官方时点关联示例](https://clickhouse.com/blog/clickhouse-fully-supports-joins-part1)、[22.8.5.29 HashJoin 源码](https://github.com/ClickHouse/ClickHouse/blob/v22.8.5.29-lts/src/Interpreters/HashJoin.cpp)。

<a id="closed-attribution-report"></a>

## 午夜订单归因日结：为什么昨天最后半小时也要封账？

**归因闭窗要同时收齐付款和访问的范围。** 按北京时间付费日关账时，付款需当天，详情访问需当天及前一天最后 30 分钟。缺一个就待确认；授权来源明确交了一份空片段才等于没有访问。需要实时诊断时仍可跑原始归因 SQL，但不要把实时结果说成历史定稿。

1. 由可信的上游为每个需要的范围出具独立的冻结版本、完整行数及内容摘要。输入用非可变的版本存储；补报发新版本而不是写回原版。小型例子用[发布代码](closed_report.py)定义的协议：每个对象按键排序、紧凑 ASCII JSON，再按规范字符串排序，保留重复、取阵列 SHA-256。实际链路要另验上游能否可靠证明完整性，不能从当前 ClickHouse 内容自行反推「已采齐」。
2. 让单发布者核对前日尾段、当日访问、当日实付三份确切内容。少份、等量错人、付款单号重复均停发；用实际入库版本复用 [ASOF SQL](attribution.sql)，再逐单核对金额。任一片段限定最多 10,000 行；这是小型示例的限制，不是 ClickHouse 的规模上限。
3. 通过后按报告 ID 新增一条包含结果和依据的归档，不覆盖；同号同依据回放，同号不同依据拒绝。迟到仍可另发新版，下游按指定报告号读取。此例不包含全局最新指针、并发发布锁或跨分片原子性；ClickHouse 的排序键不等于唯一约束。真实发布者须串行化，隔离原始表写权限并落实保留期。不能据此推算转化分母或退款净额。

```sh
sh labs/clickhouse-box-visit-attribution/verify.sh --closed-report
sh labs/clickhouse-box-visit-attribution/verify.sh
```

2026-12-18，OpenAI 托管 Debian 13.7 x86_64、Python 3.12.16、真实 ClickHouse 22.8.5.29。[验证](verify_closed_report.py)核对缺前半小时、同数错人及超限拒绝发布，明确空片段可发但不产生该入口归因。旧报 101 归搜索，新报因迟到详情改为首页，两份各 2 单/300 分，原报不改，重复付款与同号换依据拒绝。合成清单与数据，未接业务采集、BI、跨库、真实发布调度或大报表。

参考：[ClickHouse ASOF JOIN](https://clickhouse.com/docs/sql-reference/statements/select/join#asof-join-usage) · [INSERT INTO](https://clickhouse.com/docs/sql-reference/statements/insert-into)。

<a id="checked-attribution"></a>

## 访问和实付已核对，计算归因之前还能补写怎么办？

**解决什么业务问题？** 当日付款、前日尾段和当日详情三份清单均核对通过。此时有人往同一来源版本插入更近的访问。再查询一次原表会读到清单外的入口，实付笔数和金额仍完全对得上。

**建议怎么使用？** [按版本读表](#closed-attribution-report)要求版本冻结后不可写，满足时无需再传一次数据。若清单由可信上游独立出具，但无法保证版本只读，且批次足够小，可以把刚核对过的行直接交给 ClickHouse。两种方式均要求串行发布。无可靠清单时只做实时诊断。参见[场景选择](../../docs/scenarios/box-visit-sales-scope.md#checked-attribution)。

### 接到日结任务

1. 沿用[表结构](verify_closed_report.py)和[清单协议](closed_report.py)。`start` 为北京时间零点对应的 Unix 毫秒。每个切片传入各自的来源版本、行数和摘要，`p` 是当日实付，`prev` 是前一天最后半小时详情所在的访问切片，`v` 是当日访问。空片段也要显式确认。付款 ID 在报告范围内须唯一，每单一个箱子。重复付款仍拒发。
2. 调用 `archive(db, report_id, start, certified, checked=True)`。这里的 `db` 除了普通查询，还必须提供 [ExternalClient.checked_query](verify_container.py)。原 Linux HTTP 例程只覆盖默认方式。示例封版仍限制每段最多 10,000 行，发布进程还要容纳核对数据、序列化内容与结果。宽行和大报表需另做容量评估。
3. 核对通过后，按 `kind` 区分付款和访问，复用同一份 [ASOF SQL](attribution.sql)。客户端把两侧数据编码为 JSONEachRow，通过标准输入和 `--external --file=-` 送入查询专用的 `checked_input`。当次计算不再按版本读回两张业务表。标识与分值为 UInt64，毫秒为 Int64。每个结果行携带收到的总行数供校验，归档前移除这个辅助列并逐单核对付款号和金额。若实付为空，仍可归档空报表。
4. 同号同方式同清单返回 `REPLAY`，不重新读取业务表。新方式在依据中增加 `input_mode=checked-rows-v1`，与原方式混用同一报告号返回 `REPORT_CONFLICT`。旧档继续按原方式读，不能靠重放修正历史错误。需要重算时，核对原始证据，另发新号并保留原版。

### 如何重跑

在仓库根目录运行。需要 Python 3.10+、可通过本机 Unix socket 访问的 Docker 和已有的 `clickhouse/clickhouse-server:22.8` 镜像，无需 pip 包。保持 Python 断言开启。

```sh
python3 -B labs/clickhouse-box-visit-attribution/verify_container.py
```

[运行入口](verify_container.py)依次为实时归因、不可变版本封账和新方式创建三个独立实例。复用[隔离脚本](../clickhouse-visit-pv-uv/verify_docker.py)，容器禁用外部网络，使用内存数据目录和容器内回环客户端，退出时核对归属并删除。本机命令不下载镜像。核对实际打印版本、每个 `created` 对应的 `removed`、原归因 8 单 3600 分中 3 单 1600 分可归因、原封账两版各 2 单 300 分、下列五行与退出码 0。

```text
PASS same-version view after checks: reread=home, checked=search; both 101 / 320 cents
PASS stale claims refused for new ID; corrected version=home; original replay=search
PASS extra payment excluded; empty report archived; sealed empty views keep 320 unassigned
PASS malformed JSON or missing final view -> no report; intact retry -> archived
PASS 1200 UInt64 orders and escaped entry replay; 8 report IDs, no external table retained
```

**2026-12-20 本机实测**　macOS 26.5 arm64、Python 3.13.7、ClickHouse Server 和随镜像提供的客户端，服务端版本 22.8.21.38，镜像 ID 前缀 `91ec6443b1b5`。[测试断言](verify_checked.py)在第三段核对完、归因查询发出前，用另一客户端提交插入。两次完整运行均通过。

| 变动 | 核对与恢复 |
| --- | --- |
| 前日搜索详情在午夜前 1000 ms，付款在午夜后 500 ms。核对后补进午夜后 100 ms 的首页详情 | 刻意破坏旧路径的不可变前提后，重读原表得到首页。新路径归搜索，两者都是 101 号订单、320 分。带旧清单换新报告号重新核对会得到 `UNRECONCILED:v`。更新来源和清单再另发新版才归首页。 |
| 核对后补入 102 号付款 700 分 | 本次只有原单 320 分。旧清单试发新号得到 `UNRECONCILED:p`。若原来就显式封空了访问切片，实付仍保留但不分配入口。 |
| 传入破损 JSON，或恰好在完整付款行后截断而丢掉最后一条访问 | 前者客户端报错，后者仍能解析但返回 `EXTERNAL_COUNT_MISMATCH`。确认两次均未写报告，完整重传原号后只存一条。归档请求本身若丢回包，先核对原号，不要盲目插入。 |
| 1200 单，订单号从 2 的 63 次方开始，入口含中文、换行、制表符、引号和反斜线 | 逐行核对号码、金额和入口，原号回放一致。归档正文也走标准输入，查询结束未留下外部表。 |

总行数检查只覆盖数量差异。此例依赖本机可信客户端，未验证传输中等量替换、真实上游封账、多发布者、分布式执行、大报表吞吐或实际 BI。来源在核对前已变更且清单不符时必须拒发，不会自动推断缺失内容。

参考 [ClickHouse 外部表](https://clickhouse.com/docs/engines/table-engines/special/external-data)、[22.8.21.38 客户端示例](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/engines/table-engines/special/external-data.md)和 [ASOF JOIN](https://clickhouse.com/docs/sql-reference/statements/select/join#asof-join-usage)。
