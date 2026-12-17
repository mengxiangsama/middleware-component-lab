# MySQL：连续 30 天没访问，回来后是否付费

解决报表把月初缺历史、埋点断档或当天较早的付款误当回流付费。[方案和取舍](../../docs/scenarios/dormant-user-return-payment.md)。

## 最小复现

在仓库根目录：

```sh
sh labs/mysql-dormant-return/verify.sh
```

非 root，Python 3.10+、pip、curl。Linux x86_64 需要 dpkg-deb、sha256sum 和脚本下载的 libaio。macOS arm64 需要 tar 和 shasum。脚本校验 MySQL Community 8.0.46 并安装 PyMySQL 1.1.2，使用回环 TCP/TLS 的一次性库，无需 Docker。只查单列可沿用现有 MySQL 驱动。

## 接入和核对

- 上游先把登录会员访问及有效实收时刻统一到同一时区和精度。本实验输入已按北京时间归日，SQL 不再转换；需使用有效收款而非订单创建、通知到达或未支付。以稳定收款引用规范化来源，付款数据中的正额成功收款才参加。窗口从已有历史计算，末尾才筛报表日期。
- 以 `member_id + biz_day` 合并访问，`MIN(visited_at)` 是当日第一笔。以 12 月 2 日为报表日，上一次是 11 月 1 日时，11 月 2 日至 12 月 1 日正好 30 个完整无访日期，`DATEDIFF=31`；上一次是 11 月 2 日则只有 29 个。当天连续访问及多笔实收不重复计人。
- 按来源发布完成日，缺标记同未完成。生产中应在同一个事务/读取版本发布事实与标记，不根据有无事件推断齐备性；只关访问标记只能先判回流，不能定回流付费数。报表只有 `visit_ready=1` 且 `payment_ready=1` 才公布当日最终回流付费数；`member_id=NULL` 为无候选的元信息行，不是会员。
- `NO_PROVEN_PREVIOUS_VISIT` 表示已有历史未证明来过，非“从未访问”。因保留期或历史标记缺失影响识别时，另标覆盖限制；补录应重算受影响的前后访问间隔。当前示例测试关闭标记的变化，未验证真实批次并发或历史保留策略。
- MySQL 的 [LAG 与窗口](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html#function_lag)、[日差](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_datediff)；[查询](returns.sql)、[造表与断言](verify_return.py)。

## 2026-12-10 实测结果

OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2；合成五位会员：

| 数据变化或样本 | 结果 |
| --- | --- |
| 缺 11 月 19 日的访问批次 | 反查中间 30 日发现缺口，回流与付费待统计 |
| 补访问批次，12 月 2 日收款还未关账 | 回流可确认，付费待统计 |
| 两边完成 | 1 位回流后付费；回访前 1 ms 付款和同毫秒不计，首次看到者不计，29 个空白日不计 |
| 同一人两次访问、两次随后成功收款 | 只计 1 人，按布尔存在性而不是联表行数计人 |
| 日期在 LAG 前过滤；无访问的报表 | 前者丢掉所有旧日期；后者区分数据未齐和已齐为零 |

没有接 Quick BI、真实埋点和支付系统；未测规模、退款、时区转换和多个接收源关闭。

## 注册后首次访问并付费

```sh
sh labs/mysql-dormant-return/verify.sh --first-visit
```

同版真实 MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、Linux x86_64 / CPython 3.12.16，2026-12-10。[first-visit.sql](first-visit.sql) 以登记的真实注册日为基线。接入报表时按业务日提交会员首次有效访问、结算成功的支付及各日收齐标记。识别基于稳定会员身份、同一时间口径与注册前本不应有同会员访问；若有更早已观测记录，保守地不归为首次。发出最终人数前，调用方须独立核对报告当日是否齐备，包括没有候选记录时。不同于原模式，覆盖按会员从注册日查到报表日，不用统一最近 30 天假设过去无数据。

| 合成对照 | 结果 |
| --- | --- |
| 11 月 1 日注册，两人 12 月 2 日都访问且随后支付 | A 第一次访问，归迟到首访；B 注册当天已访问，归回流。同一份输入执行两条 SQL，人数各 1，不是同一人。 |
| 11 月 2 日才注册，或当天第一次访问前已支付 | 前者只有 29 个完整日期，后者不算首访后付款。无可信注册日也不计，单列未知。 |
| 10 月 29 日注册，缺 10 月 30 日访问批次 | 最近 30 日齐备仍需待核对；关闭缺失批次后暂归迟到首访；后续补录 10 月 30 日访问后，重新查询移出首访，转到实际回流。 |
| 收款尚未关账、两次访问和两笔付款 | 未关账不公布最终付费；齐备后仍只计一个人。 |

新增模式与原 `verify.sh` 分别运行。未对接实际注册/访问合同、用户重开号、BI、支付、归因顺序或性能，历史更正仅实测同库查询重新分类，不包含产线发布流程。日期函数依据 [MySQL DATEDIFF](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_datediff)和[8.0.46 官方实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_create.cc)。

<a id="paired-release"></a>

## 补录历史访问时，怎样同时核对迟到首访付费和回流付费？

**解决什么业务问题？** 12 月 2 日有 3 位符合口径的付费会员。4 号原本是迟到首访，补入 10 月 30 日的访问后应改为老客回流。如果补录在两次查询之间提交，先查首访会把他算两次，先查回流则会漏掉他。对两列取并集只能消除重复，找不回漏掉的人。

**建议怎么使用？** 两列一起展示时，用 [`read_day`](paired.py) 在同一 MySQL 只读事务里取数。只看当前结果可到此为止。需要回答“昨天发出的名单里 4 号在哪一列”时，再用 [`publish` 和 `read_release`](archive.py) 在单进程 DuckDB 文件中按发布号保存人数和会员判断。历史版保留的是分类结果，重算原始事件还需要单独保存输入版本。

### 接入报表任务

1. 先按同一业务时钟和稳定会员键准备 [InnoDB 访问、实收和完成日表](verify_return.py)与[注册表](verify_first.py)。示例用北京时间，要求连续 30 个完整无访日，并且当日首次访问之后有正额实收。同毫秒不计。需要上游保证事实和完成标记同步生效。
2. `open_source()` 返回指向同一库的全新 PyMySQL 连接，使用默认元组游标。传入 `datetime.date` 类型的业务日。`read_day` 为下一笔事务指定 `REPEATABLE READ`，以 `START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY` 启动，在该连接依次运行[迟到首访](first-visit.sql)和[回流](returns.sql)。取完即结束读事务，不在写文件时占用源库快照。
3. 两边按会员号有序对齐，逐人检查两列判断是否相容。人数相同仍要比 ID。用 `len(report.first_paid)` 和 `len(report.returned_paid)` 取两列人数。只有同一份通过核对的单日报表才能直接相加。跨日报人数还要按会员去重。
4. `Pending` 表示暂停发布整份合报。最近 31 个日期少访问标记、当日收款未关账、注册未知或需要判断首访却缺更早的历史，都先核查并补全再重读。其他异常也不发布，丢弃两份中间结果，不能只重试第二条查询。空日也要检查完成标记，齐备后才是 0。单看已证回流可沿用原查询，合报要求两列都能出最终值。
5. 可选归档使用 DuckDB 1.4.4。每个源和业务口径使用独立文件，先在空闲连接调用 `initialize(db)`。单写者在发报前调用 `publish(db, release_id, day, open_source)`，同一事务写表头与全部会员判断，核对后提交。将发布号随报表返回。汇总和下钻均绑定此号，用 `read_release(db, release_id)` 查回。没有表头返回 `None`，已封空日有表头、明细为空。
6. 提交前失败整版回滚。提交应答不明时重开文件先查原号。同号同日返回已存结果，跨日复用报错。确认无此版才可重试，届时会重新读源库，期间已提交的更正可能纳入。要更新已发报表就换新号。这里没有跨库事务、自动分配发布号或自动切换最新版。

### 复跑与核对

在仓库根按需选择命令。前两条是原查询回归。第三条只用 MySQL 核对两列，输出 `MySQL only: 2+1 then 1+2`。第四条额外用 pip 在临时目录安装 DuckDB 1.4.4，验证归档。无需提供业务库连接。脚本退出会删除合成数据和归档。

```sh
sh labs/mysql-dormant-return/verify.sh
sh labs/mysql-dormant-return/verify.sh --first-visit
sh labs/mysql-dormant-return/verify.sh --snapshot
sh labs/mysql-dormant-return/verify.sh --paired
```

**2026-12-18 实测**，macOS 26.5 arm64、CPython 3.13.7、MySQL Community 8.0.46/InnoDB、PyMySQL 1.1.2 回环 TLS、DuckDB 1.4.4。复用已校验包和全新下载各联调一次，结果一致。[夹具及业务断言](verify_paired.py)在第一条查询取数后、第二条查询前让另一真实连接提交更正。快照测试先把新连接的会话默认值设为 `READ COMMITTED`，只对本次读事务设置 `REPEATABLE READ`。前两条原命令也分别通过。

| 核对点 | 结果 |
| --- | --- |
| 自动提交分读 | 先读首访再读回流得到 `[1,4]+[2,4]`，反向读取两列为 `[1]+[2]`。混版判断及两边各 5 人但身份不同都被拒绝 |
| r1 取数时补入历史 | 5 名访客中首访付费 1、4 号，回流付费 2 号。1 号多次访问和收款只计一次，3 号不足 30 天，5 号同毫秒付款不计 |
| r2 重新读取 | 首访只有 1 号，回流为 2、4 号。两版总数都是 3，逐人复核只有 4 号改列。反向撤销历史时，已开启的快照仍保持原结果 |
| 失败与恢复 | 用临时唯一索引使第二条明细违反约束，回滚后表头和明细均为 0。去掉故障后原号重试成功。关闭再打开文件，已提交原号可不读 MySQL 直接取回，换日期被拒绝 |
| 资料未齐 | 缺注册、注册后旧日缺口、近期访问未齐或收款未齐均不产生发布记录，修复后可重试。无访客日从缺日到只关访问都待统计，收款关账后才发布零人 |

在归档连接上可用以下 SQL 复核本例两个已知版本，脚本在清理前也执行这两项核对。汇总中 `r1` 为 5、2、1，`r2` 为 5、1、2。两版候选名单相同，本例按会员内连接只查分类变化，若名单可增删还需核对两侧独有会员。

```sql
SELECT release_id, visitors, first_paid, returned_paid
FROM paid_release ORDER BY release_id;

SELECT a.member_id, a.first_state, b.return_state
FROM paid_member a JOIN paid_member b USING (member_id)
WHERE a.release_id='r1' AND b.release_id='r2'
  AND (a.first_state <> b.first_state OR a.return_state <> b.return_state);
```

只验证小型合成报表。本次未重跑 Linux 分支。全量历史窗口、明细驻内存和逐行归档不适合作为大表吞吐证据。未验证真实埋点、支付、BI、跨进程多写、存储故障、归档权限或保留期限。实际保存会员级判断前需要确定访问控制和保留规则。

[MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [快照事务语法](https://dev.mysql.com/doc/refman/8.0/en/commit.html) · [DuckDB 1.4 事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [并发范围](https://duckdb.org/docs/1.4/connect/concurrency.html) · [1.4.4 官方事务示例](https://github.com/duckdb/duckdb/blob/v1.4.4/test/sql/transactions/test_basic_transactions.test)
