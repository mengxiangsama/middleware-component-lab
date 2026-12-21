# MySQL → ClickHouse：价格精度已经丢了，扩列不会恢复

**解决什么业务问题？** 卡价变动原本是 0.0098，分析库里却显示 0 或 0.01。需要先判断缺的是前后价格、独立变动额，还是只是查询展示。

**建议怎么使用？** 对同一事件核对 MySQL、ClickHouse 表与真实数据类型。对原本独立存储的变动额原样传输，不用已经四舍五入的前后价格重算。确有可信四位小数源时，逐列定范围，先回填影子表对账；只有二位旧值时，保留事实并标记旧精度，补零不是恢复。

若回填任务已经显示成功，先看[写前拒绝有损转换、写后逐条核账](#checked-backfill)。

## 接入和核对

1. 用只读元数据先看实际列和单位。MySQL 可在 `information_schema.COLUMNS` 查 `COLUMN_TYPE`、`NUMERIC_PRECISION` 和 `NUMERIC_SCALE`；ClickHouse 查 `system.columns` 的 `table,name,type`。如果入口是 Distributed，同时辨认真正存储数据的 shard-local 表并核对各分片，不只改入口；不要假定所有引擎都支持 `FINAL`。确认 `price_change` 是金额、比例还是其他单位，不把所有列一律加宽。
2. 在同步或回填入口使用固定小数或文本绑定；比如 Java 用 `BigDecimal` 读取和传递，而不是 `double`。安装 [测试表结构](schema.sql) 后，[验证程序](check_price.py) 由 PyMySQL 取 MySQL Decimal，再以文本参数送入单节点 ClickHouse。写入前校验符号、最大绝对值和小数位；小数位从 2 改 4 也要保持必要的整数位。比如原 `Decimal(10,2)` 有 8 位整数；`Decimal(10,4)` 只剩 6 位，若仍需 8 位则用 `Decimal(12,4)`。
3. 按同一事件 ID 和同一版本对比原始值、变动额、是否能从可信源补齐。先复核已知四位小数的小样和旧范围内的大金额，再考虑切换。生产并发写入时另定水位、双写/补写及回退策略；本例不提供线上迁移脚本。

```sh
sh labs/mysql-clickhouse-card-price/verify.sh
```

需要非 root Linux x86_64、Python 3 与 pip、curl、dpkg-deb、tar 和 SHA 校验工具。脚本拉取固定发行包，在隔离的回环实例运行，无 Docker，退出删除测试数据与依赖。

| 合成输入和路线 | 前价 → 后价 | 已存变动额 / 重新相减 |
| --- | --- | --- |
| 精确源先按试验中的 ClickHouse 文本转换截至二位，再扩原表 | 12.3400 → 12.3400 | 0 / 0 |
| 只拿到 MySQL 两位端点、四位变动额，原样复制 | 12.34 → 12.35 | 0.0098 / 0.0100 |
| 从可信四位源回填，端点用 `Decimal(12,4)` | 12.3401 → 12.3499 | 0.0098 / 0.0098 |

宽列同时保住 99,999,999.9900，旧整数范围没有因增加小数位被压缩。MySQL 二位列的取整与本实验中指定的 ClickHouse 文本截断不是同一规则；不能把本例当作某个 CDC 或 BI 的实际转换证据。若没有可信的四位来源，不能反推两端或靠改列“修好”差值。

2026-12-10，托管 Debian 13 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB/TLS → ClickHouse Server 22.8.5.29 回环 HTTP / 本地 MergeTree。未测 Distributed、ReplicatedMergeTree、生产迁移、实际 CDC、Java driver、并发、权限和 Quick BI；旧版本仅用于隔离兼容复现。

参考：[MySQL 定点类型](https://dev.mysql.com/doc/refman/8.0/en/fixed-point-types.html) · [MySQL 取整](https://dev.mysql.com/doc/refman/8.0/en/precision-math-rounding.html) · [ClickHouse Decimal](https://clickhouse.com/docs/sql-reference/data-types/decimal) · [22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。

<a id="checked-backfill"></a>

## 插入成功、行数和总额也对，卡价回填能交给报表吗？

**解决什么业务问题？** MySQL 保留了五位小数，报表只接收四位。允许去掉末尾的零，不能静默截断第五位。重试还可能把一行写两遍，或把两次变价对错事件。仅看写入返回、行数和合计金额都可能漏掉问题。

**建议怎么使用？** 对能冻结的小批次，用独立的事件清单和原始定点值先校验整批。每次尝试独占一张新表，逐事件读回核实后才交给下一步审批。若第五位有业务含义，停止回填，评审更高精度和下游支持。只有低精度历史时，先按[原例](#接入和核对)查可恢复范围。

### 同步服务里的接入顺序

1. 冻结同一批次的权威明细和批准的事件 ID 清单。示例在 [snapshot](check_docker.py) 中用 PyMySQL 读取 `DECIMAL(14,5)`，`MANIFEST` 独立列出四个合成事件。一个 ID 对应一个已确定的版本。若有多版，先固定修订号再取数。清单只能检验身份覆盖，无法证明上游已把正确金额绑给正确事件。
2. [prepare](guard.py) 检查正 UInt32 事件号、唯一性、清单一致性和每个金额。前后价为非负 `Decimal(12,4)`，上限 99999999.9999。独立变动额为有符号 `Decimal(10,4)`，绝对值上限 999999.9999。只接收有限 `Decimal`，在独立上下文中缩至四位，遇到非零舍弃位即拒绝。不能先转浮点或在源查询里强制四舍五入。
3. 在隔离库内用 [new_stage 和 load_once](guard.py) 新建 MergeTree、核对实际列名和类型、检查空表，再逐行写入。客户端接口为 `query(sql, format=None, params=None)`，参数来自已校验的整数和定点文本。[原 write 函数](check_price.py)用于复现有损路径，不能拿来做输入校验。
4. `check_stage` 读取四列，与写前保存的每个事件逐列比对。拒绝重复 ID、缺失、额外行和错位。变动额独立比较，事件 2 的前后价相减为 0.0100，仍须保存来源的 0.0098。

```python
from guard import new_stage, load_once

candidate = new_stage(db)
checked = load_once(db, candidate, frozen_rows, approved_event_ids)
```

只允许正常返回的 `checked` 进入后续审批。输入错误先改源并重新冻结。插入中断、回包丢失或读回不一致时，隔离本次候选，保留原批次和失败位置，另建新表重跑。切勿向原表追加。逐行写入不具备整批回滚能力，`ORDER BY` 也不会阻止重复行。空表检查不能代替互斥，验证期间不允许其他写入者，正式报表不读候选表。实际切换、失败表保留和回收由发布流程负责。

### 在已有本机镜像上复现

准备 Python 3.10+、PyMySQL 1.1.2 和使用本地 Unix 套接字的 Docker，已有 `mysql:8.4`、`clickhouse/clickhouse-server:22.8` 镜像，使用本地上下文且未设置 `DOCKER_HOST`。从仓库根运行。两个 Python 验证入口均拒绝优化模式，以免略过断言。

```sh
docker image inspect --format '{{.Id}} {{.Architecture}}' mysql:8.4 clickhouse/clickhouse-server:22.8
python3 -B -u labs/mysql-clickhouse-card-price/check_docker.py
```

[MySQL 启动器](../../scripts/lab_mysql_docker.py)只发布回环随机端口，使用 TLS。[ClickHouse 启动器](../clickhouse-visit-pv-uv/verify_docker.py)使用无网络容器和容器内客户端。二者均按本地镜像 ID 启动，不拉镜像，数据在临时文件系统中，退出按身份清理。可在 [exercise](check_docker.py) 结束前用 `db.query` 核查刚返回的表，示例已执行对应断言。

```python
print(db.query(f"SELECT event_id,old_price,new_price,price_change FROM {checked} ORDER BY event_id", "TSVRaw"))
```

**2026-12-20 实测**　macOS 26.5 arm64、Docker Desktop 引擎 27.3.1、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13 InnoDB、ClickHouse 22.8.21.38 本地 MergeTree。合成数据，旧版 ClickHouse 仅用于兼容复现。旧例扩列不复原、独立差值与八位整数范围也在这一组合复跑通过。

| 输入或故障 | 业务核对结果 |
| --- | --- |
| 将 12.34019 和 0.00971 直接按四位转换 | 本次文本转换写入成功，读回 12.3401 和 0.0097。另测 100000000 和 -1000000 在这一写入路径均可写入，分别超出端点和变动额的声明范围 |
| 合法首行后跟第五位非零、越界、负端点或 ID 溢出 | 整批拒绝，目标仍为 0 行。另验重复、空清单、缺号、浮点、空值和非有限输入 |
| 端点列误建为 `Decimal(10,4)` | 拒绝写入，目标为 0 行 |
| ClickHouse 的 `CHECK` 故意拒绝事件 2 | 事件 1 已真实写入，逐行对账失败。直接重跑被拒绝，旧表仍为 1 行 |
| 同一份四行输入另建表重跑 | 4 行逐项一致，包括 12.34010、99999999.99990 和正负 999999.99990。即使调用方十进制精度设为 5，末尾零仍能无损去掉 |
| 重复事件 1 挤掉事件 2，或互换事件 1 和 2 的金额 | 前者仍有 4 行，后者行数、不同 ID 数和三列总额全相同。两张错误表均被拒绝，原正确候选按倒序输入复核仍通过 |

脚本用数据库约束制造中途失败，未注入真实断网。未测试生产 CDC、持续写入下的水位、分片、并发发布、自动回收或 BI 切换。数据量过大时不能直接沿用全量内存比较和逐行请求。

参考 [ClickHouse 22.8.21.38 Decimal](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/data-types/decimal.md) · [类型转换](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/functions/type-conversion-functions.md) · [MySQL 定点测试](https://github.com/mysql/mysql-server/blob/mysql-8.4.13/mysql-test/t/type_decimal.test) · [PyMySQL 转换](https://github.com/PyMySQL/PyMySQL/blob/v1.1.2/pymysql/converters.py) · [Python 定点校验](https://docs.python.org/3.13/library/decimal.html#decimal.Decimal.quantize)。

<a id="online-catchup"></a>

## 回填卡价时 MySQL 还在写，怎样补上新变化？

**解决什么业务问题？** 从旧版复制数据时，新到报价的事件号可能比已复制的还小；源端也可能撤回或更正已有事件。按最大事件号续传，会漏掉这些变化。

**建议怎么使用？** 已有不可变、按提交顺序可连续读取的变更记录时，先固定一版基线，再按提交修订号分批复制变化。读方在切换前继续查询旧表。没有可信的源变更日志时，选择一致快照加维护窗口，或先建立并验证 CDC 位点和保留期；不能把事件主键当提交游标。

### 最小接入

1. **MySQL 写入端**：在同一事务里用 `SELECT head ... FOR UPDATE` 锁住这份报表的计数行，追加一条有独立修订号的定点金额记录，再更新头号。撤回也追加记录，不删历史。普通业务事件号只用于标识对象。所有写入端都遵守此协议，不能绕过；一次事务一条修订是本例的简化。
2. **同步任务**：获取头号 `hi`，从只读的上一版复制到专属候选表，通过 `WHERE rev > ? AND rev <= ? ORDER BY rev LIMIT ?` 分页读取。每页应连续，源值检查沿用 [guard.py](guard.py)，读回比较逐修订内容。这里源历史不删不改，因此分多个短读也能按固定边界得到相同结果。
3. **ClickHouse 查询端**：按事件使用 `argMax(tuple(前价, 后价, 变动额, 撤回标记), rev)` 取整行，再过滤撤回；先过滤撤回会把旧版本显示回来。候选独占写入，校验通过就不再修改，避免同一修订号多行造成聚合结果不确定。
4. **发布端**：在 MySQL 短事务内锁头号和当前发布指针，同时检查 `head = hi` 且基线未换，然后只更新指针。ClickHouse 写入、核对不能放进这段锁。源提前推进或其他发布已换版时，继续读旧表，用原基线重新取固定范围另建候选。读者按指针固定表名，旧版要保留到在途读者完成。

### 运行与核对

```sh
sh labs/mysql-clickhouse-card-price/verify-catchup.sh
```

入口在 Linux x86_64、非 root 环境下下载校验过的 **MySQL 8.0.46、ClickHouse 22.8.5.29** 与 PyMySQL 1.1.2，使用独立临时目录，各起一个回环实例，无需 Docker。见[代码](check_catchup.py)和[运行入口](verify-catchup.sh)。

2026-12-21，Python 3.12.16：初始版 2 只有事件 90 和 91；建版期间源头从 3 到 5，版 3 不发布，版 2 不变。版 5 含晚到的事件 7（差 0.0001）、更正后的事件 90（差 0.0100），撤回的 91 不再显示。回滚事件 99 不留记录也不占用修订号，旧基线不能重复切换。普通及 Python 优化模式均实测。每页一条是为了核对分批边界，不是寻优结果。

本例是小批和单节点，验证了两个 MySQL 连接交错提交和 ClickHouse 实表读回，未验 CDC、强停、主从切换、分片或高并发发布延迟。持续写入时要求 `head = hi` 可能一直无法切换；有允许滞后的业务应明确公布快照的修订号和时效，有零滞后硬要求的应另行设计短暂写入交接和超时回退。旧表清理、批量性能和全量迁移不在此例。官方参考：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[ClickHouse argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax)。
