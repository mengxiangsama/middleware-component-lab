# 钱包流水同名类别：显示文字和业务码分开

**解决什么？** 两种来源都显示「充值」，报表却需要分开，且新版改名或调整枚举顺序后历史备注不能变。

**怎么用？** Java 使用显式稳定代码，MySQL 按代码和币种分别统计。历史备注保留原值，当前标签在读取层渲染。读到未知码保留原值待核对，不计入未经批准的充值指标。若明细和小计对不上，先查[账户编号与读取时点](#statement-snapshot)。

| 方案 | 适用情况与取舍 |
| --- | --- |
| Java 显式代码＋MySQL 原始流水（推荐） | 业务代码已明确；无需修改历史备注。[Java / JDBC / MySQL 实测](../../labs/mysql-wallet-event-codes/README.md) |
| 显式类别映射 | 有「自助充值」等业务报表口径时，按核准的代码集合汇总。线上查询只验单一规则。已有固定流水时可用 [DuckDB 版本映射](#revision)。 |
| 按展示名或枚举顺序 | 不采用，改文案或重排会让旧记录含义漂移，且同名会把不同来源混算。 |

[带租户与账户范围的查询和断言](../../labs/mysql-wallet-event-codes/WalletCodes.java) · [表结构及数据](../../labs/mysql-wallet-event-codes/fixture.sql)。合成代码 4 和 11 保持 500 与 100，同名合并的错误对照为 600；未知码保留 30，不加入自助充值。旧数据有缺码时先核对来源，不用当前标签猜。此处不改余额或撤销原交易；原账返还见[兑换撤销](wallet-redemption-reversal.md)。

<a id="statement-snapshot"></a>
## 钱包明细和充值小计差一笔，或大编号查成了小号，怎么出一张对得上的账单？

**建议怎么用？** 先核对账户范围，再核对读取时点。单个 InnoDB 库、明细量可控、页面同时要明细和分组小计时，用 [WalletCodes.report](../../labs/mysql-wallet-event-codes/WalletCodes.java) 在同一连接的短只读 REPEATABLE READ 事务里完成两次普通查询。第一次一致读决定这张单的范围，期间提交的充值留到下一次整单读取。

- 从授权上下文取得租户和账户。两列都是有符号 `BIGINT`，Java 全程用 `long`，分别 `setLong`。如调用方把 4294967303 和 4294967306 强转成 int，会查成 7 和 10。快照无法纠正已被截断的参数。
- 只查小计时直接用 `grouped`。明细已全部在内存时，也可以按业务码和币种精确累加，避免第二次查库。[对照例程](../../labs/mysql-wallet-event-codes/VerifySnapshot.java)用完整自助充值明细复核 CNY 小计。分页结果不能代表整单。
- SQL 汇总超出 long 范围时回滚，丢弃本次结果。核实金额范围或账本后重新读整张单，不能拼接前次明细。独立提交的多笔业务不会因快照自动成为一笔事务。跨库汇总、跨请求固定历史版本未验。

从根目录运行 `sh labs/mysql-wallet-event-codes/verify.sh --snapshot`。2026-12-22 在 macOS arm64、JDK 21、MySQL 8.0.46、Connector/J 8.4.0 联调。自动提交读到 810/850，READ COMMITTED 事务读到 850/900，短只读可重复读得到 900/900，下一张为 960/960。见[依赖和实测](../../labs/mysql-wallet-event-codes/README.md#statement-snapshot)与[运行脚本](../../labs/mysql-wallet-event-codes/verify.sh)。

<a id="revision"></a>

## 充值分类改了，怎样按旧口径复算同一批流水？

**先固定输入，再指定版本。** 有可重复读取的授权明细、单人离线复核时，用 DuckDB 在同一份明细上比较两套规则。实时账单仍用[同库一致读](#statement-snapshot)。只有展示名变化时继续按原码统计即可。没有保留历史输入时，改用旧规则查询今天的流水不能还原旧报表。

在报表导入后，用 [publish 和 report](../../labs/mysql-wallet-event-codes/verify_classification.py) 核对审批清单、绑定租户和账户并指定版本。[分类 SQL](../../labs/mysql-wallet-event-codes/classify.sql) 分币种列出计入、明确排除和待核金额。缺版本直接报错，同号改规则必须换版本。示例将合作方入账加入第二版合并指标，不能把它解释为自助充值增长。

在独立 Python 环境安装 duckdb==1.4.3，从根目录运行 `python3 -B labs/mysql-wallet-event-codes/verify_classification.py`。2026-12-27 两次文件库实测，重开后 CNY 新版 600、旧版仍为 500，未知 30 单列。[完整命令与证据](../../labs/mysql-wallet-event-codes/README.md#revision)。本组只读合成数据，未联调 MySQL 或审批系统。

<a id="frozen"></a>

## 钱包流水笔数和金额都没变，如何发现等额换单？

**有独立留存明细时，在历史报表生成前逐行核对。** 仅比较金额、笔数或分类版本会漏掉同额换单。需要复现指定账期时，由授权服务选择该期该账户的只读 Parquet 和对应审批清单。缺少可信留存时只能说明当前读数，不能证明旧账未变。

在 [checked_report](../../labs/mysql-wallet-event-codes/verify_frozen.py) 内核对工作库的账户明细与分类表，再用同一事务调用[版本汇总](../../labs/mysql-wallet-event-codes/verify_classification.py)。差异时中止出表，核实输入后重建离线副本。实时展示仅需一次一致读时可用[原 MySQL 方案](#statement-snapshot)，省去归档比对。

[运行和证据](../../labs/mysql-wallet-event-codes/README.md#frozen) · 2026-12-27，DuckDB 1.4.3。两次实测均拦下等额换单和分类漂移。核对后另一连接改为 777，本次仍出 500，下次拒绝。只验单机留存副本，未验上游封账或跨库导出。
