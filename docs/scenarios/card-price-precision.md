# 卡价变动为什么丢了四位小数？

**解决什么业务问题？** 同一条卡价变动，在 MySQL 和 ClickHouse 查出的前后价、变动额不一致。既要保留原来的小数位，也不能因为扩小数位而把可保存的大额价格范围缩小。

**建议怎么使用？** 先逐列对账，不一键改类型。若原始变动额有四位，就原样传；若旧价新价都只剩二位，不能从它们找回小数。若原始四位值仍存在，再先回填隔离表核对数据。

| 方案 | 适用条件 | 验证 |
| --- | --- | --- |
| MySQL 固定小数 → ClickHouse 精确入库或回填 | 原始端点、变动额至少一项仍有可信精度 | [真实双库例程](../../labs/mysql-clickhouse-card-price/README.md)：22.8 实测扩列不复原，保留独立差值和整数范围；[检查脚本](../../labs/mysql-clickhouse-card-price/check_price.py) |
| [小批回填写前预检、写后核账](#checked-backfill) | 源值可能超过约定范围，或中途失败后要重跑 | 双库实测第五位截断、重复行和总额不变的错位 |
| [源未停写时按提交修订号追平](#online-catchup) | 源可保留不可变修订，补录、更正和撤回需在切换前对齐 | 双库实测阻止旧候选、保留旧表和分批追平 |
| 窗口计算保留时间范围之前的上一价 | 原始数据本来精确，首条差值却为空或错用窗口内记录 | [独立窗口例程](../../labs/clickhouse-price-window-predecessor/README.md)，版本与证据独立，不代表旧版联合通过 |
| 只做展示格式 | 源、库中值已经正确，仅界面少显示小数位 | 先比原始值；没有验证实际 BI 展示 |

2026-12-10 的原实验使用 Linux x86_64、MySQL 8.0.46 和 ClickHouse 22.8.5.29。已有本机 Docker 镜像时也可用下节的双库入口。

```sh
sh labs/mysql-clickhouse-card-price/verify.sh
```

合成价格 12.3401→12.3499，变动 0.0098。仅按二位端点重算可能错误得到 0 或 0.0100，取决于此前如何缩小。定位时先查源列和单位、同步绑定及 ClickHouse 实际承载表；仅扩大旧表字段不能替代可信源回填。双库验证使用隔离小表，不代表已验证分布式集群、实际 CDC 或生产切换。

<a id="checked-backfill"></a>

## 四位卡价回填显示成功，为什么还要查每条记录？

**解决什么业务问题？** 写入返回成功，五位源价 12.34019 却变成 12.3401。把两条变价金额互换，报表的行数和总额也不会变。若重试时直接再写一次，还可能重复计价。

**建议怎么使用？** 有可信原始值和独立的事件清单、能冻结小批数据时，按[整批预检和逐事件核对](../../labs/mysql-clickhouse-card-price/guard.py)回填。只有历史二位值时，先查原始来源。遇到有意义的第五位，保留原记录并评审扩展精度，不能悄悄截断。

1. 同步服务用 PyMySQL 读取原始定点值。端点和变动额分别校验符号、范围和缩位是否无损。事件号不能重复，必须与批准的清单一致。
2. 每次独占一张新建的 ClickHouse 本地表。核对列类型后写入，按事件 ID 读回前价、后价与独立变动额。只把校验通过的候选交给发布流程。若有一行失败，保留失败表待查，另建表重跑。空表检查不能协调并发写入。
3. 在仓库根运行 `python3 -B -u labs/mysql-clickhouse-card-price/check_docker.py`。见[依赖和核账示例](../../labs/mysql-clickhouse-card-price/README.md#checked-backfill)及[双库断言](../../labs/mysql-clickhouse-card-price/check_docker.py)。

2026-12-20，macOS arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13、ClickHouse 22.8.21.38。实测非法批次零写入，第二行触发约束后原表留一行，新表重跑四行一致。重复挤掉另一行和总额不变的金额错位均被拒绝。仅合成小批、同一事件一个固定版本，未验证生产水位、并发切换或分片。见[维护记录](../maintenance-log.md)。

<a id="online-catchup"></a>

## 回填期间还有新报价，怎样切版不漏小号和撤回？

**解决什么业务问题？** 卡价迁移时源端仍在补录、更正和撤回。以最大事件号续查，晚来的小号不会进目标，按事件号也不能发现原事件的更正。

**建议怎么使用？** 写入方能提供同事务的提交修订日志时，用[固定上界的分批追平](../../labs/mysql-clickhouse-card-price/README.md#online-catchup)：MySQL 管修订日志与发布指针，ClickHouse 按修订复制到隔离表并逐修订核对。业务程序按已发布表查；到切换时源已推进，先保留旧版，再从已核对的基线重跑。没有记录原始修订时，改用可信源快照和计划维护窗口，或先做未验证的 CDC 接入，不把普通自增主键当作提交游标。

在仓库根运行 `sh labs/mysql-clickhouse-card-price/verify-catchup.sh`。2026-12-21，Linux x86_64、MySQL 8.0.46 与 ClickHouse 22.8.5.29：[代码](../../labs/mysql-clickhouse-card-price/check_catchup.py)验证卡价源从 3 到 5 后拒发旧候选，补进事件 7、更正 90、撤回 91，回滚不占号，旧版仍可读。[入口](../../labs/mysql-clickhouse-card-price/verify-catchup.sh)只验证小批、同一 MySQL 与单节点 ClickHouse；未验真实 CDC、持续高写入、分片和跨机发布。
