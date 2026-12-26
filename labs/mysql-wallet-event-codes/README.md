# 钱包流水同名「充值」，统计不能按展示名合并

**解决什么？** 自助充值代码 4 有 500 个最小货币单位，合作方入账代码 11 有 100；旧界面都叫「充值」。新版本改中文描述、调整 Java 枚举顺序，或读到尚未认识的 99，都不能改历史记账或悄悄把金额算进「自助充值」。

**怎么用？** MySQL 存明确、不可随版本重用的业务码、币种、最小货币单位和记账时备注。Java 枚举显式持有代码，另映射当前语言的标签；将原始代码与历史备注一同作为读侧事实。指标需要合并时用明确、可审核的分类映射，不依赖中文或枚举位置。

1. 接入账户流水查询：从业务授权确定租户和账户，预编译绑定两者。对账取原码、币种、有符号最小单位金额、原备注；当前显示文字由 API/UI 当下映射，不覆盖记账描述。备注不是分类键，也不要向未授权受众显示可能敏感的原备注。
2. SQL 先按租户与账户过滤，再按 `event_code, currency` 分组；金额不要用浮点或跨币种相加。Java 从 `SUM` 取精确值，再做受检范围转换。跨账户统计时同样要分别验证授权、资产口径和汇总范围。
3. 读到未知码仍保留原码、金额与可见的审计信息，使用「未知类型 (99)」等回退文案。写入命令只接受其支持的代码，不把未知码归作充值。本例只验证识别结果，不是实际写入命令处理。
4. 业务要「自助充值」时，本例显式选 4，CNY 得 500。若财务确认 11 也归到某个合并指标，可单独定义新映射并标明口径与生效时间；别从同名标签推导。只有标签的历史行先做可追溯对账，不按当前标签反填。持久映射表适用于映射由业务维护时；在线版本发布未验，离线复核见[分类版本](#revision)。

## 运行及核对

从仓库根执行 `sh labs/mysql-wallet-event-codes/verify.sh`。需非 root、JDK 21（java、javac、keytool）、Python 3/pip 和 curl。Linux x86_64 另需 dpkg-deb 与 sha256sum，macOS arm64 见[本机运行](#statement-snapshot)。下载校验固定 Connector/J 8.4.0 与隔离 MySQL 发行物；例程用仅可读数据库账号、回环端口和隔离 CA，不需 Docker。应用最小依赖是 `com.mysql:mysql-connector-j:8.4.0`；不需要 Maven 运行实验。生产连接应验证证书和主机身份，例程用本地临时 CA 的 `VERIFY_CA`，不意味着生产可省略主机校验。

[表结构与合成流水](fixture.sql) · [实际 JDBC 查询与断言](WalletCodes.java) · [隔离测试入口](check.py)。2026-12-15 OpenAI 托管 Debian 13 x86_64、JDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46、Connector/J 8.4.0。CNY 代码 4、11、99 分别为 500、100、30；USD 代码 4 的 20 单独保留。同名错误汇总 600；自助充值按显式规则得 500。重排枚举及改显示名后历史字段不变，其他租户及账户不入结果。未接真实账本、命令写入、历史数据迁移、语言包更新服务、导出或 BI。

官方资料：[Java Enum](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Enum.html) · [Connector/J 语句](https://dev.mysql.com/doc/connector-j/en/connector-j-usagenotes-statements.html) · [MySQL 8.0.46 源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。

<a id="statement-snapshot"></a>
## 充值入账时，怎样让同一张账单的明细与小计吻合？

**建议怎么用？** 先确保授权范围没有缩窄，再给整张账单一个读取时点。需要同时展示明细和 SQL 分组结果时，调用 [WalletCodes.report](WalletCodes.java)，返回一份不可变的明细与汇总。只需一种结果可直接查一次。见[按业务问题选型](../../docs/scenarios/wallet-event-codes.md#statement-snapshot)。

### 接入和运行

1. [表结构](fixture.sql)的租户和账户是有符号 BIGINT。原 Java 示例参数为 int，不能表示大编号。强转发生在错误对照的调用方。新入口两个参数都用 long，并以 JDBC `setLong` 绑定。仍要先核实授权，不能直接信任客户端发来的范围。
2. 给本次读取单独的连接。开始事务前选择 REPEATABLE READ、设置只读并关闭自动提交。普通明细查询先建立读视图，再按相同范围和业务码、币种求和。提交后才返回两部分。失败回滚并关闭连接，重试重新读取全部结果。不要在事务里等待导出上传。
3. MySQL 对整数求 SUM 返回精确值。用 `getBigDecimal().longValueExact()` 检查目标范围。对照测试用 BigInteger 汇总明细，避免正负流水相抵前的中间值溢出。若业务允许合计超过 long，应扩展输出类型，不能截断或无限重试。

使用上面的 JDK 21、Python 和命令行工具。macOS arm64 复用[本机发行包脚本](../mysql-commission-settlement/mysql-macos-env.sh)，使用 shasum 或 sha256sum，无需 dpkg-deb。也可通过 `LAB_MYSQL_MAC_ROOT`、`LAB_PYMYSQL_DIR`、`LAB_CONNECTOR_J_JAR` 指定已核验的 MySQL 8.0.46 解包目录、PyMySQL 1.1.2 目录和 Connector/J 8.4.0 文件。从仓库根目录执行：

```sh
sh labs/mysql-wallet-event-codes/verify.sh --snapshot
```

[隔离入口](check.py)先跑原有分类回归。报表账号仅有 SELECT；[并发对照](VerifySnapshot.java)另用仅有 INSERT 的连接，在两次查询之间完成独立提交。插入动作只用于控制测试顺序，业务接入用三个参数的 `report`。无需部署外部库。

### 2026-12-22 实测

macOS 26.5 arm64、OpenJDK 21.0.5、Python 3.13.7、MySQL 8.0.46 InnoDB、Connector/J 8.4.0、PyMySQL 1.1.2。预取依赖，默认命令和两次完整快照测试通过。下列金额均为 CNY 代码 4 的最小单位。

```text
PASS narrowed=500, exact scopes=500/610/710/810
CONTROL autocommit=810/850, READ COMMITTED=850/900
PASS REPEATABLE READ=900/900, next=960/960
PASS overflow rejected, retry=960, signed entries retained
```

- 租户 7 和 4294967303、账户 10 和 4294967306 组成四种范围。大号都强转后误取 500，完整绑定得到 810。代码 11、未知 99 与 USD 都单独核对。
- 在读完明细后依次插入 40、50、60。自动提交与 READ COMMITTED 各自看到了新小计。第三次两条查询都读到 900，下一次才包含 60。
- 另插入一条 Long.MAX_VALUE，令合计越界，整张单读取失败。测试数据再追加等额负流水，重新读取九条明细，合计回到 960。两笔都保留，不构成自动冲账授权。

限单个 InnoDB 实例的短事务和合成数据。未测线上授权、超大账单、跨库或历史封账。参考 [JLS 窄化转换](https://docs.oracle.com/javase/specs/jls/se21/html/jls-5.html)、[Connector/J 类型](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-type-conversions.html)、[InnoDB 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)和 [MySQL 聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)。

<a id="revision"></a>

## 同一份钱包流水如何保留两版充值口径？

有冻结明细且只需要单写者离线复核时，给每份输入单独建库。把输入标识、租户、账户、指标和规则版本一起写入报表记录。本例只处理一个指标，不自动推断生效日期。沿用 [fixture.sql](fixture.sql) 的 INSERT 合成数据，在 DuckDB 单独建表。未从线上取数。

1. 在 [publish](verify_classification.py) 传入候选行和独立核准的代码到布尔值清单。版本 1 仅计 4，明确排除 11。版本 2 经假设批准合并两者。99 暂无决定，仍保留在明细。租户 8 的同号规则单独维护。
2. [复合主键与汇总](classify.sql) 限制每版每码一行。事务中按全量键值核对，漏行、等量换码和重复键均回滚。中断后按原清单重试，已成功的相同版本复用，内容不同则拒绝。纠错发新版本。禁止绕过发布入口直接改历史表。
3. 从 report 进入，使用已授权的整数编号和明确版本。先核对版本存在，再左连接，避免缺版本被误报为全部待核。不要直接跳过检查调用 totals。核对 CNY 三组总和均为 630，USD 另计。若待核不为零，先查来源再决定能否出正式报表。

在仓库根目录的独立 Python 环境执行。

```sh
python3 -m pip install duckdb==1.4.3
python3 -B labs/mysql-wallet-event-codes/verify_classification.py
```

2026-12-27，macOS 26.5 arm64、CPython 3.13.7。两次独立运行均在关闭重开后核对两个版本、跨租户与跨账户隔离、大编号和未知码。

```text
DuckDB 1.4.3 rollback=3 replay=unchanged conflict=rejected
CNY v1=500 v2=600 reopened-v1=500 review=30 USD=20
```

不验证历史输入完整性、审批真实性、跨进程并发发布或 MySQL 导出。测试结束删除临时库，业务重算需自行保留授权输入与版本。

[DuckDB 示例](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.3/README.md) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [约束](https://duckdb.org/docs/1.4/sql/constraints.html)

<a id="frozen"></a>

## 如何防止历史复算时工作库换了流水？

[钱包历史复算](../../docs/scenarios/wallet-event-codes.md#frozen)若依赖可改写的工作库，保留独立于工作库的单账户 Parquet 和核准分类清单。只需比较固定输入上的两个分类时沿用[版本示例](#revision)。本例适合能将单账户两份明细装入内存的离线复核。

在仓库根目录，沿用上节 duckdb==1.4.3 独立环境，运行 [verify_frozen.py](verify_frozen.py)。

```sh
python3 -B labs/mysql-wallet-event-codes/verify_frozen.py
```

1. 用合成数据在变更前通过 COPY 留存一份 Parquet。生产应按独立报表记录绑定账期、账户、版本和文件，不接受用户指定路径。归档需要在读取期间保持不变，DuckDB 事务不保护外部文件。
2. checked_report 按流水主键排序，比较列名、顺序、类型和所有字段，再核对指定版本的完整分类清单。示例拒绝空明细，零流水需另有确认凭据。核对和 [report](verify_classification.py) 必须共用同一连接和事务。
3. 把 1 号换成 101 号时原汇总完全相同，逐行核对失败。恢复后分别改分类、传另一账户，两次都拒绝。再让第二连接在核对后提交金额变更，检查当前读数和后续重试。失败时回滚读取，不返回部分结果。重开仍不符应停报，核实并重新导入正确副本。测试只撤销临时库中的合成改动，不回写业务账本。

2026-12-27，macOS 26.5 arm64、CPython 3.13.7，两次独立文件库输出一致。next 是未做归档核对的直接查询。

```text
DuckDB 1.4.3 same-total swap=blocked rules=blocked wrong-account=blocked
snapshot=500 next=777 next-check=blocked reopen=blocked restored=500
```

未覆盖归档和工作库同时出错、真实审批、上游漏记、大账单或多进程写入。[Parquet 读写示例](https://duckdb.org/docs/1.4/data/parquet/overview.html) · [事务范围](https://duckdb.org/docs/1.4/sql/statements/transactions.html)
