# pandas 按注册批次区分首日消费和累计 LTV

## 这个组件在项目中解决什么问题

商城报表把注册用户和支付记录关联后，一位用户可能出现多行。若把关联后的行数当人数，或把后续日消费一起显示为「首日消费」，数字就会失真，即使关联本身没有重复。pandas 可明确核对关联基数、业务时区、观察窗和固定人数分母。

预期是 7 个注册成员的某批次，首日总消费 9 分，次日新增 198 分；累计到次日 207 分，不被当成首日消费。

商城和抽奖可能上报同笔成功收款时，先做[跨源收款检查](#capture)。核对 MySQL 报表时，直接看[同一快照下复算两路实收](#same-snapshot)。以下是单一支付源的离线示例。

## 怎么使用

1. 准备 Python 3.9+，在虚拟环境运行 `python -m pip install -r labs/pandas-cohort-day-window/requirements.txt`。注册源以会员 ID 唯一，单一消费源以成功支付事件 ID 唯一，金额用整数分，输入明确为 ISO 时间戳（带时区）。
2. [示例](cohort.py) 将 UTC 转成北京时间业务日，以注册日筛选队列，按会员关联支付，指定 `validate="many_to_one"`。排除注册时间之前的支付以及范围外的日期，而不是先把关联行数当人头。
3. 将 `day_index=0` 单独求和。累计指标用 0 到 n 日之和除以原注册人数，始终包含未付费会员。用 `display_ltv` 从整数分和人数直接生成两位小数的展示值。仅当数据源确认该日期已完整覆盖时才把无消费填 0；未观察完整显示为待统计。金额相等不代表重复，去重应核对业务事件 ID 而不是 `SUM(DISTINCT amount)`。

```sh
python3 -B -m unittest discover -s labs/pandas-cohort-day-window -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、pandas 2.2.3，合成数据与真实 pandas 运算。

| 指标 | 预期和实测 |
| --- | --- |
| 注册人数与首日消费 | 7 人，4+4+1=9 分 |
| LTV0 | 9/7，显示 1.29 分/人 |
| LTV1（包含首日） | (9+198)/7，显示 29.57 分/人 |
| 缺数据与重复键 | 完整无消费填 0，未完整拒绝出数；重复会员或事件 ID 则拒绝 |

验证跨 UTC 与上海午夜、注册前支付及观察窗外数据。未接生产数据库或 BI，不证明实际队列存在这些金额。退款、跨渠道支付合并和数据完整水位需按真实口径另行处理。

- [pandas merge 官方文档](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DataFrame.merge.html) · [时区转换](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DatetimeIndex.tz_convert.html) · [官方 merge 实现](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/reshape/merge.py)

<a id="same-snapshot"></a>

## 同一批新客，为什么离线 LTV0 是 3.62，MySQL 却是 3.63？

**解决什么业务问题？** 比较报表总览时，29 分除以 8 名注册用户等于 3.625 分/人。保留两位小数，取偶得到 3.62，正数逢半向上得到 3.63。两者差 0.01 **分/人**，仅据此不能判定少收了一分钱。另一个常见原因是两次读取之间刚好补齐了某天的付款记录或完成标记，导致参与计算的人发生变化。

**建议怎么使用？** 数据源在同一 InnoDB 实例且明细量可控时，把报表 SQL 和导出的注册、支付、封账明细放在同一只读一致快照。独立计算每个队列和总览，先逐行比对口径与金额，再比展示值。只核对单队列时用上面的 `cohort_totals`。需要扣退款时看[净 LTV 核查](../../docs/scenarios/signup-payment-ltv.md#refund-time)，不要把负付款塞进本例。

### 接入与选型

1. **报表读端**用 [verify_mysql.py 的 begin、extract 和 report](verify_mysql.py) 对照[原 SQL](../mysql-cohort-payment-ltv/ltv.sql)。同一连接使用 `REPEATABLE READ` 和 `START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY`。固定注册日期区间、北京业务日、最远 D 序与总览模式。取完一整份输入即可结束事务。独立文件交付还需可信的同批次证明。
2. **输入检查**见 [prepare](cohort.py)。仅当源表契约明确 UTC 时才为无偏移的 MySQL `DATETIME(3)` 附 UTC。外部时间戳须带偏移。原先把 `2026-12-01T23:59:59` 无条件当作 UTC，若原意是北京时间，4 分就从 D0 错到 D1。缺时区先退回来源核实。商城和抽赏只在两路业务不重叠时按 `(stream, event_id)` 分开认单，示例两笔编号 2 的 4 分都计入。同源同号停算核对。若两个来源会报同一笔收款，先按权威收款标识归一。
3. **离线复算**见 [audit](audit.py)。只算已结束且从注册日起每天两路都完成的前缀。缺中间一天就停止累计。逐列汇总只看当列是否完成，固定曲线只纳入最远日也完成的队列。未成熟的队列仍可有完整的 D0 明细。已经封账的空日才记 0。保留所有原注册人，包括未支付者。
4. **展示与比对**用 `display_ltv(总整数分, 观察人数)`。先合并整数分和人数，最后用整数商余数按正数逢半向上保留两位小数。不要平均各行已舍入人均，也不要依赖当前 Decimal 上下文。按范围、队列日期、D 序核对行键，再比总注册人数、观察人数、首日金额、累计金额、人均金额。SQL 的首日字段只在 D0 有值。观察人数为 0 时金额和人均留空。
5. **重试与恢复。** 任一键或字段不一致就停止使用本次核对结果，先查快照、资格日期、双源覆盖和整数分。读取失败时放弃整批，重新获取同一快照中的全部输入。核对本身只读，可重复执行。示例的写操作只生成和改变隔离样本。若要复核已发布的旧结果，需保留原版和来源，另看[发布版与明细](../../docs/scenarios/signup-payment-ltv.md#published-net)。

### 一次跑完单测和真实联调

准备 Python 3.13、pip、本机 Docker 和已存在的官方 `mysql:8.4` 镜像。仓库根运行以下命令。只做离线单测可省去最后一行 Python 命令和 Docker。[测试启动器](../../scripts/lab_mysql_docker.py)使用独立容器、内存数据目录和随机回环端口，校验 TLS 并在退出时清理。[MySQL 样本和原回归](../mysql-cohort-payment-ltv/verify_ltv.py)的原生入口仍核对 8.0.46，新 Docker 入口单独检查 8.4 系列。

```sh
(
  set -eu
  deps=$(mktemp -d)
  trap 'rm -rf -- "$deps"' EXIT
  python3 -m pip install --no-cache-dir --only-binary=:all: --target "$deps" \
    -r labs/pandas-cohort-day-window/requirements.txt \
    -r labs/mysql-commission-settlement/requirements.txt 'numpy==2.2.6'
  export PYTHONNOUSERSITE=1 PYTHONPATH="$deps"
  python3 -B -m unittest discover -s labs/pandas-cohort-day-window -v
  python3 -B labs/pandas-cohort-day-window/verify_mysql.py
)
```

**2026-12-22 实测**　macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6、PyMySQL 1.1.2、MySQL 8.4.13 InnoDB。共 [9 项单测](test_cohort.py)通过。两次全新实例联调均通过，关键结果如下。

| 核对步骤 | 应看到的结果 |
| --- | --- |
| 固定队列，12 月 4 日抽赏未封账 | 9 人中只有前两批 7+1 人可观察到 D1。D0 为 29/8 → 3.63，D1 为 227/8 → 28.38。取偶对照 D0 显示 3.62 |
| 改为逐列统计，保持相同快照 | D0 观察 9 人，D1 观察 8 人。不能用这两列判断同一批人的增长 |
| 在 SQL 读取后由另一连接补封账 | 旧结果与新输入混用时报人数不符。原快照的两路结果仍一致。新快照固定 9 人，D0 为 1029/9 → 114.33，D1 为 1227/9 → 136.33 |
| 没有队列能覆盖到最远日 | 总览观察 0 人，金额和人均都为空，输出 `pending=NULL` |
| 另一个样本中 12 月 2 日缺一来源，12 月 3 日队列无消费且已完整覆盖 | 12 月 1 日队列的 D1 待统计。固定队列 D0 为 0/1 → 0.00 |
| 离线边界 | 1 分和 0 分分别除以 201 都显示 0.00，仍检出金额不同。先转 Python 整数再累加，避免有符号 64 位最大值再加 1 变负 |

范围仅限北京时间、正向实收、小批量数据与本例 SQL 精度。两边汇总一致不能证明逐笔支付归属、来源完整性或批次一致。未验生产 BI、跨库快照、大规模长事务、退款和极端精度下的数据库除法。上方旧 pandas 样本中 A、B、C 三人付款，MySQL 首批只有一人付款。两例都得到 7 人 9 分，不能当作同一批数据的交叉验证。

官方资料见 [MySQL 精确值舍入](https://dev.mysql.com/doc/refman/8.4/en/precision-math-rounding.html)、[InnoDB 一致读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)、[Python Decimal 取整规则](https://docs.python.org/3.13/library/decimal.html#rounding-modes)、[pandas 时间解析](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/tools/datetimes.py)和[合并验证示例](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge.py)。

<a id="capture"></a>
## 商城和抽奖各报一次同笔支付，为什么新客人均翻倍？

来源内的事件号唯一，无法证明两笔钱独立。若一行表示一笔完整成功收款，且渠道保证商户内收款流水号唯一，合并两个来源后用 [audit_captures](audit.py) 代替 audit，参数不变。适用同一租户、币种、金额单位和冻结批次。只有已确认来源互斥时才直接用原入口。

1. 在原始支付行补上 provider（支付机构）、merchant（渠道商户号）、capture_id（成功收款流水号）。三列用权威原始文本，保留前导零，禁止缺失和首尾空白。不能用订单号、金额相同或时间相近推断同笔。
2. 在注册队列过滤前，用 [duplicated](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.duplicated.html) 标记完整三列键的所有重复行，按输入顺序从 1 报告位置。即使会员或金额不同也要暂停整批。不同商户或机构可以同号。再按原规则核对来源事件号、完成标记和分母。
3. 核查渠道流水和归属后生成新的完整批次，重新确认两源封账，再从头复算。不能默认保留第一行，也不要把重复上报当退款。已发布错误数据需另走版本纠正流程。输入必须固定，示例只返回内存结果，不并发发布。

2026-12-29，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。仓库根在独立环境运行：

```sh
python3 -m pip install pandas==2.2.3 numpy==2.2.6
python3 -B labs/pandas-cohort-day-window/verify_captures.py
python3 -B -m unittest discover -s labs/pandas-cohort-day-window -v
```

[对照示例](verify_captures.py)中两人注册，仅 A 支付 900 分。事件 m1、d9 指向同一流水，原入口算成 1800 分。给定核实后的商城归属重算，两轮均输出（单位分）：

```text
unchecked D0=1800 LTV0=900.00
repeated capture at records [1, 2]
corrected twice D0=900 registered=2 LTV0=450.00
```

[10 项测试](test_cohort.py)通过，含同号不同商户、流水前导零、改金额、改会员及缺封账。未验真实流水映射、跨批重叠、退款或 MySQL 联调。一个收款拆成多行分摊时须先核对分摊总额与收款，不可直接使用本规则。
