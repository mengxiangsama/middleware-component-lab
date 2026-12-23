# MySQL：先选发货单，再展开运单

解决发货列表少单、拆单、总费用重复。先用 MySQL 8.0 的 CTE 固定符合筛选的发货单与当页 ID，再左连接运单，含总数与费用的同一条查询输出给列表服务。见[方案与替代方式](../../docs/scenarios/shipment-header-pagination.md)。

## 最小运行

在仓库根目录：

```sh
sh labs/mysql-shipment-header-page/verify.sh
```

需要非 root Linux x86_64、Python 3 与 pip、curl、dpkg-deb；脚本沿用锁定的 MySQL Community 8.0.46 服务端包、libaio、PyMySQL 1.1.2，启动只绑定本机临时端口的 MySQL/InnoDB 实例，无需 Docker。运行结束删除临时数据库和下载文件；不碰既有数据库。应用内只需常规 MySQL 驱动，[page.sql](page.sql) 的命名参数是 PyMySQL 写法，迁入 MyBatis 时改用绑定参数（如 `#{size}`），不要拼接输入。

## 接入与对照

1. 按页面约定确定一行是发货单，不是包裹。每张单的费用已存在发货单上；在 `eligible` 中应用所有单据条件和数据权限。若要按运单找发货单，用 `EXISTS`；随后用另一处 LEFT JOIN 读回当页所有运单。
2. `page` 先以 `created_at DESC, id DESC` 限制发货单数；外层须再次明确排序，运单按自身 ID 排。接口按 shipment_id 保序聚合；tracking_id 为 NULL 表示该单运单为空，不是删除该单。
3. `totals` 只对候选发货单计数和汇总。结果每行重复携带总数/费用，接口只读一次。越界或没有命中时 SQL 仍返回一行统计，shipment_id 为 NULL 时只返回空列表，不生成空单。列表使用数据库内一次读；多个分页请求不共享快照。
4. 示例索引为单据 `(created_at DESC, id DESC)`、运单 `(shipment_id, tracking_no)`。业务库可按固定仓区/状态及运单号选择性检查索引和执行计划；频繁统计全量费用时须评估必要性。本次不证明索引性能，也未运行 MyBatis 自动生成 count。

## 2026-12-10 实测

OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2、回环 TCP/TLS，合成 3 张发货单。103 与 102 创建时间相同，各 ¥8；101 ¥4 且没有运单。每页 2 张单。

| 查询 | 核对结果 |
| --- | --- |
| 先连明细再 LIMIT | 第一页只有 103 的 A、B，第二页又有 103 的 C 和 102 的 D；如果按两页结束，101 消失。对连接结果直接 SUM 得 ¥36，SUM(DISTINCT 费用) 又把两张同价单错并成 ¥12。 |
| 发货单先分页 | 第一页 103[A,B,C]、102[D]，第二页 101[]；全筛选范围 3 张、¥20。 |
| 运单号等于 B | 匹配 103 后仍返回 A、B、C；全筛选范围 1 张、¥8。 |
| 越界 / 无匹配 | 两者列表均为空；越界仍是 3 张、¥20，无匹配则 0 张、¥0。 |

未连接线上应用、承运商、真实履约数据；未验跨请求插入/删除、插件改写、权限配置及性能。[MySQL LIMIT](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [CTE 派生优化](https://dev.mysql.com/doc/refman/8.0/en/derived-table-optimization.html) · [EXISTS](https://dev.mysql.com/doc/refman/8.0/en/exists-and-not-exists-subqueries.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL 8.0.46 官方源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46).

## 按奖品价值查发货单

同一个 SKU 发货时每件 ¥12.50，现在每件 ¥20。一单发 3 件再送 1 件零价奖品：历史价值 ¥37.50，当前估值 ¥60；直接加目录单价只得 ¥20。筛选闭区间 ¥30–50 时，按历史价纳入，按当前价不纳入。预约金额、运费、成交款都不是这个指标。

```sh
sh labs/mysql-shipment-header-page/verify.sh --value
```

[查询](value-page.sql)使用同一个发货行聚合结果做页面和计数（金额以整数分储存）：

1. Mapper 校验 `mode` 仅为 `booked` 或 `current`，`view` 仅为 `range` 或 `pending`，金额上下限有序，页大小有上限。发货行上的实际数量、有效行和写入快照的时机须先确认。当前目录价每个 SKU 至多一条；如果按商家、区域或时点区分，要用完整键选定唯一价，避免重复连接。
2. `priced` 选约定单价，`rollup` 按发货单加总件数、缺价件数及件数 × 单价。有任一行缺价，整单值为 NULL，不能当作 0 或把部分已知小计冒充总值。真实的零价格可以参与聚合；示例无有效项的单不进入这两个视图。
3. `eligible` 先筛区间或缺价，再取页；同一发货单集合计数，不用当前页数量推总数。越界页返回总数但无单。若下一页前目录改价，当前估值列表允许变化；需要可跨请求复现的列表时，另做定价版本/快照，本例未测该能力。

2026-12-10，环境同上。真实 MySQL 断言：¥30 和 ¥50 均命中，¥50.01 不命中；历史页 103/102、再 101，总数 3。当前页 102/101，总数 2。104 共 6 件、2 件缺价，不进入金额范围；筛选 ¥0–0 时只命中已知零值的 105。先取未筛选的第一页再筛时 105/104 均不合格，会错误得到空首页。只修改当前目录并补上缺价 SKU 后，103/104 当前估值变为 ¥49.98，当前范围总数变 4；历史价 103 仍 ¥37.50、104 仍待核对。未验证真实商品目录、生产 Mapper、性能、并发快照或历史价回填。

[MySQL 聚合函数与 NULL](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html) · [精确数值表达式](https://dev.mysql.com/doc/refman/8.0/en/precision-math-expressions.html)。

## 发货导出为空时核对排除条件

```sh
sh labs/mysql-shipment-header-page/verify.sh --export-scope
```

这条命令复用上述 MySQL 8.0.46 启动方式，不连实际仓库。先看[方案与诊断边界](../../docs/scenarios/shipment-export-filter.md)。`export-scope.sql` 中 `tenant` 应来自服务端身份，`type` 是已校验的业务筛选，`policy` 显式传已知渠道、经批准纳入未知渠道，或者仅供授权人员核对原因；业务接口不该允许用户自己选择租户或扩大权限。例子每张发货单至多匹配同租户的一条商品记录，商品渠道拒绝名单为固定非空值 8、9。

### 2026-12-10 实测

同上：OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2。合成基础 6 张单；另有不同配送类型、不同租户作为对照。

| 查询 / 阶段 | 可见结果 |
| --- | --- |
| 使用原形态 NOT IN 排除，名单含一条 NULL | 0 张；匹配主播为假，其他与 NULL 比较不能变真。 |
| 按同租户 NOT EXISTS，并明确外层会员须已知 | 4 张（101、103、105、106）；名单中重复的主播、同 ID 的其他租户不影响判断。 |
| 限已知且允许的渠道 | 1 张（101）。103 商品没有匹配，105 渠道 9 禁止，106 有商品但渠道未知，原因分别保留。 |
| 业务允许未知渠道 | 3 张（101、103、106），仍不包括主播、身份未知或已知禁止渠道；普通导出默认仍只要已知允许的渠道。 |
| 删除名单 NULL / 两侧显式过滤 NULL | 前者使严格旧查询恢复到 1 张；后者在同一租户、同样空值策略下，与 NOT EXISTS 得到相同 4 张候选。 |

不要因为查到空结果就修改数据。先用合成样本逐层断开条件，并用授权审计核对原因和范围。这里只执行了真实 MySQL 查询，没有运行 MyBatis/JDBC 导出、Excel 写入、生产权限或实际数据。依据：[MySQL 比较与 IN](https://dev.mysql.com/doc/refman/8.0/en/comparison-operators.html) · [外连接与 NULL](https://dev.mysql.com/doc/refman/8.0/en/outer-join-simplification.html) · [8.0.46 比较源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_cmpfunc.cc) · [MyBatis BoundSql](https://mybatis.org/mybatis-3/apidocs/org/apache/ibatis/mapping/BoundSql.html)。

<a id="split-snapshot"></a>
## 分三次查询时，让总数、发货单和运单看到同一个版本

**解决什么业务问题？** 列表接口分别查总数和运费、查当页发货单、批查当页运单。仓库若在查询之间新增单据或修改运单，只保证这三条 SQL 的筛选相同还不够：一次响应可能说有 2 张单，却列出 3 张。

**建议怎么使用？** 能用一条 SQL 时优先用本例的 [先分页再展开](page.sql)。如果必须拆查，三个普通 SELECT 用同一物理连接、同一个短的 InnoDB `REPEATABLE READ` 只读事务。没有事务和使用 `READ COMMITTED` 的事务，都会在下一条 SELECT 看到后来提交的数据。

```sql
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;
-- 1. SELECT COUNT(*), SUM(...) FROM ... WHERE 统一的权限与筛选
-- 2. SELECT 当页发货单 ... ORDER BY created_at DESC, id DESC LIMIT ...
-- 3. SELECT 运单批量明细 WHERE shipment_id IN (...当页绑定 ID...)
COMMIT;
```

在列表服务方法入口建立事务，分页插件的 count、Mapper 的主列表、运单批查都用同一事务连接。不要把 count 放到异步任务、路由到另一连接或把普通 SELECT 改成锁定读来冒充快照；空页跳过明细批查。快照仅覆盖一次请求，不能冻结用户翻下一页时的数据。组件证据仅限 MySQL；框架接入时核对实际隔离级别和连接绑定，不默认认为加上“只读”就够。

```sh
sh labs/mysql-shipment-header-page/verify.sh --snapshot
```

[双连接断言](verify_snapshot.py) 精准在 count 后提交第 103 张单，在当页列表查询后提交 102 新运单以及改运费。2026-12-11，托管 Linux x86_64、MySQL 8.0.46 InnoDB 回环 TCP/TLS、CPython 3.12.16、PyMySQL 1.1.2：

| 读取方式 | 这一次列表响应 |
| --- | --- |
| 自动提交或同连接 READ COMMITTED | 总数 2 / 运费 ¥12；列表已 3 张，旧运费的 102 配到新运单 B-new |
| 同连接 REPEATABLE READ 一致性快照 | 同一次响应是 2 张、¥12、旧运单 B；期间写数据的连接已提交 |
| 结束事务后重新查询 | 一条查询返回新版本：3 张、¥19、B-new |

未测试 Spring/MyBatis 插件与连接池分流、生产数据、权限、跨页快照或性能。依赖和清理沿用本分册页首的固定发行包运行器。参考 [InnoDB 一致性非锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [事务启动与快照](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

<a id="mybatis-export-binding"></a>

## MyBatis 发货导出没数据：是真正零行，还是参数根本没绑定上？

**先把导出失败与成功零行分开。** SQL 注释 `/* 核对 #{tenantId} */` 里的占位符也可能被 MyBatis 生成一条参数映射，但驱动不把注释里的问号当作 JDBC 参数；这时绑定就失败，不是数据库查出空表。若执行成功但仍是 0 行，再查业务筛选，例如排除名单含 NULL、已选渠道被禁用，或者该员工确实没有可导出的发货单。

1. **接口边界**：认证后的租户、允许导出的发货 ID、是否允许未知渠道由服务端确定，不直接相信网页参数；无权限或授权列表缺失时不得扩成全部。示例的[实际 XML](ShipmentExportMapper.xml)使用 `<choose>` 做空集合短路，非空 `<foreach>` 用 `#{id}` 逐项绑定；这不是线上鉴权实现。
2. **业务 SQL**：在已授权范围内按租户查询，同租户 `NOT EXISTS` 排除主播、拒绝无法确认的空会员。普通导出明确排除未知渠道及禁用渠道；获准的模式可以显示未知渠道，但仍不能导出已禁渠道。详情审计仍走上面的分类 SQL。
3. **诊断**：只在隔离样本查看 `MappedStatement.getBoundSql(...).getParameterMappings()`；不要用 SQL 字符串里数问号的办法判断可绑参数，也不要在生产日志展开私密字段。移除注释里的绑定语法，或把解释写为 XML 注释。保留 JDBC 失败，不生成成功的空文件；只有 Mapper 成功返回空集合，才走“无匹配记录”分支。
4. **核对**：示例在同一真实 MySQL 内对照遗留 `NOT IN`、修正的 SQL 与真实 Mapper，且分别切换 Connector/J 客户端与服务端预处理。预处理开关是诊断对照，不是修复。Java 入口为 [VerifyMapper.java](VerifyMapper.java)。

```sh
sh labs/mysql-shipment-header-page/verify.sh --export-mapper
```

要求非 root Linux x86_64、JDK 21（含 keytool）、Python 3、curl、dpkg-deb。脚本启动隔离 MySQL，验证本轮 JAR 摘要，使用测试实例 CA 和 Connector/J `VERIFY_CA`；生产连接另按系统要求配置身份校验、服务账号与连接池。已有固定版本的两个 JAR 可通过 `LAB_MYBATIS_JAR`、`LAB_CONNECTOR_J_JAR` 提供，不修改预置文件。

**2026-12-12**：托管 Debian 13 x86_64、OpenJDK 21.0.13.1、MyBatis 3.5.19、Connector/J 8.4.0、MySQL 8.0.46，Python 夹具用 PyMySQL 1.1.2。故意留在 SQL 注释的参数让 MyBatis 产出 2 条映射，但驱动识别 1 条；客户端预处理报 `Parameter index out of range`，服务端预处理报 `Parameter index out of bounds`。正确 Mapper 在两种模式得到同样结果：已知合规 [101]；放行未知时 [101,103,106]；权限仅有 [101,103,108] 时只返回 [101,103]，其中 108 属于其他租户。仅授权禁用渠道那条、空权限列表或缺失列表时均成功返回 []。基础 SQL 的六条、已知非主播四条、允许已知渠道一条仍成立；带 NULL 的旧 `NOT IN` 成功执行但返回 0，和绑定异常不同。

没有接生产 Mapper、MyBatis-Plus 插件链、Controller、Excel 生成、连接池或大量授权 ID；本例只演练普通导出授权范围，不扩张未知渠道权限。官方：[MyBatis 动态 SQL](https://mybatis.org/mybatis-3/dynamic-sql.html)、[Mapper 参数绑定](https://mybatis.org/mybatis-3/sqlmap-xml.html#parameters)、[Connector/J 预处理参数](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-prepared-statements.html)。

<a id="export-grant-epoch"></a>

## 异步导出已排队或已生成，撤销店铺权限后不再交付

**解决什么问题？** 仓库同事有某店铺权限时申请导出发货单。主管撤权时文件可能还在生成，也可能已经生成。业务要求撤权提交后，发起的新下载不得取得该店文件；重新授权也不复活旧报表。

**怎么使用？** 数据和授权规则都在一个 MySQL 主库、初始下载是小文件时，用店铺授权代号和私有产物。代号按「租户、账号、店铺」保存，**任何影响该范围的授权变更都要在同一事务中更新代号**，包括撤销后重授；保留授权行，不能删除再用旧代号重建。请求发起者由认证系统识别，不从链接或浏览器传参认定。

1. **登记**：锁住授权主键行，确认有效后写任务，保存租户、申请人、店铺和当前代号。队列只需要内部任务身份；没有使用此示例测试真实队列。
2. **生成与发布**：生成用同一次主库查询检查任务、授权和源数据范围，不把同店铺编号当成跨租户标识。CSV 只在内存暂存；发布才再次锁授权行并核对代号和有效状态。撤权先提交则丢弃暂存，不写产物；重复完成不覆盖已发布产物。不要持着授权锁做长查询、压缩或网络上传。
3. **下载**：交付服务使用独立的新主库语句，同时联接当前授权和任务所属人、租户、店铺及代号，只在全部匹配时读出私有产物。示例不存在、还未发布、无权限都回 404 且无附件；空但有权限的文件仍是 200，有表头。使用 `Cache-Control: private, no-store` 并避免公开或脱离授权检查的文件 URL。数据库异常在实际服务应当按故障处理、拒绝交付，不回退到缓存授权。

```sql
SELECT j.payload
FROM export_job j JOIN shop_grant g
  ON g.tenant_id = j.tenant_id AND g.actor_id = j.actor_id
 AND g.shop_id = j.shop_id AND g.edition = j.edition AND g.active = 1
WHERE j.tenant_id = ? AND j.actor_id = ? AND j.job_id = ?
  AND j.payload IS NOT NULL;
```

**替代与取舍：** 短同步导出可按当前权限直接生成，适合可在单请求内完成、无持久化下载链接的报表；长异步与大文件一般用私有对象存储，需另设计经授权的下载代理、临时对象与发布状态、清理和重试。仅缩短签名 URL 的有效期不等于撤权立即生效。此方案控制撤权提交**后开始鉴权**的请求，不回收已下载的内容，也不强停已经通过检查的传输；旧副本或旧长事务不能代替当前授权。样例授权维度仅为店铺，不验证角色继承、多个店铺打包、消费重试、业务渠道过滤、对象存储/CDN、实际 Excel 或线上身份系统。`http.server` 只用于回环测试，不作生产服务器。

```sh
sh labs/mysql-shipment-header-page/verify.sh --export-grant
```

**2026-12-14 实测**（OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16/PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TCP/TLS，CPython HTTP 回环）：[隔离建表](export-grant.sql) · [运行断言](verify_export_grant.py)。T1 店铺 4 文件 101、105；同编号的 T2 店铺只有 204，T1 同租户另一个账号无内容；T1 有权空店只下载表头。第三连接观察到发布等待授权主键，撤权提交前已存在的文件仍可获取，提交后新请求是 404、无附件字节；正在生成的另一个任务没有 BLOB，已经生成的旧 BLOB 保留且不可由该入口下载。重授后旧两项仍不可用，新代任务可正常生成下载。仅使用合成编号，不含真实运单或个人信息。

[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [8.0.46 实现](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/storage/innobase) · [Python 3.12 HTTP 测试服务器](https://docs.python.org/3.12/library/http.server.html)。

<a id="frozen-xlsx-retry"></a>

## 冻结小批发货单并原样重下 XLSX

[接入方案](../../docs/scenarios/shipment-header-pagination.md#frozen-xlsx-retry)。2026-12-17，OpenAI 托管 Debian 13 x86_64，MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2、openpyxl 3.1.5。先在实验虚拟环境安装 `openpyxl==3.1.5`，运行 `sh labs/mysql-shipment-header-page/verify.sh --frozen-export`。

| 核对 | 结果 |
| --- | --- |
| 接单后改价、新增发货单 | 原任务仍是两张单（含一张空单），合计 350 分；新任务三张、1,250 分 |
| Worker 写入后注入异常 | 回滚，仍不能下载，不交付部分文件 |
| 两个 Worker 产出不同字节、相同业务行 | 在 MySQL 按两条真实连接核对任务主键等待；第一个文件提交后第二个只查已发布，不覆盖 |
| 新起独立进程下载原任务 | 逐字节等于唯一交付件，读取重新计算 SHA-256；换仓区复用原编号拒绝 |
| 超过示例行数 | 5,001 行拒绝，任务行与冻结明细一并回滚 |

[官方 InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [openpyxl 读取与写出说明](https://openpyxl.readthedocs.io/en/3.1.3/optimized.html)。这里的冻结行与文件不得在发布后原地更改；未做对象存储签名、权限或到期清理策略。

<a id="exact-channel-selected-export"></a>

## 发货导出指定精确渠道和勾选范围

**要解决什么问题？** 同时选择渠道 3 和「仅导出勾选」，文件应只包含当前有权限、仍匹配渠道 3 的勾选发货单。不能因为同时有禁用名单，就把精确渠道条件拿掉：渠道 3 不在禁用名单 8、9 中，两者同时成立。

**怎么接入？** 沿用本节的 MyBatis 3.5.19 和 Connector/J 8.4.0。导出请求先区分「按筛选导出」和「仅导出勾选」，校验渠道是业务允许的精确编号。服务端构造租户、可导出 ID、配送方式和未知渠道策略，不能把客户端传的勾选 ID 当授权。调用 [Mapper 的 list](ShipmentExportMapper.xml)，渠道未指定时才略去等值条件，仅勾选模式追加另一个 ID 条件。空或缺失的勾选列表用 AND 1 = 0 兜底；不影响原来的授权列表检查。拿到结果后再进入文件生成。面向大量授权 ID 时可改用服务端授权关系表做连接或 EXISTS，这里未验证其计划与性能。

从仓库根目录运行：

```
sh labs/mysql-shipment-header-page/verify.sh --export-mapper
sh labs/mysql-shipment-header-page/verify.sh --export-scope
```

2026-12-23，OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、真实 MySQL 8.0.46，分别启用和禁用 Connector/J 服务端预处理。合成租户的默认已知渠道结果是 [201,202]；显式含未知则是 [201,202,204]。精确选择 3 即使允许未知也只返回 [201]，精确 4 返回 [202]，精确 9 被禁用并返回空。精确 3 加混合勾选仍只导 201；只选错渠道、未授权、其他租户，或勾选为空、缺失时均为零行。原有 SQL 空行和注释绑定失败继续分别核对。

只验证 XML、JDBC 与隔离库返回的发货单 ID，未接生产数据、身份服务、页面、Excel 写入或并发快照。依据：[动态 SQL](https://mybatis.org/mybatis-3/dynamic-sql.html)、[MyBatis 3.5.19 上游 foreach 示例](https://github.com/mybatis/mybatis-3/blob/mybatis-3.5.19/src/test/resources/org/apache/ibatis/submitted/foreach/Mapper.xml)、[MySQL 比较、IN 与 NULL](https://dev.mysql.com/doc/refman/8.0/en/comparison-operators.html)。

<a id="frozen-xlsx-selection"></a>

## 仅导出勾选：超时重试后怎样保留原来的发货行？

**用任务号绑定规范化的请求范围。** 在服务入口校验仓区和导出模式，把未指定选择（全部）与显式空选择分开。本例把最多 500 个正的 BIGINT ID 排序去重，以版本化的字节串记录请求。若只勾选且未选单，查询匹配零行，示例生成仅含表头的文件；产品也可以在入队前提示用户选择。MySQL 先登记任务，在同一事务按仓区和勾选 ID 冻结明细；遇到同号等待后，读取已有仓区和请求串，匹配则返回已有任务，不重新读业务表。冲突时要求不同任务号，不能把两组选择合并。

openpyxl 仅从冻结行生成文件；写出后发布一次，下载取已核对的原字节。选中但不属于已授权仓区的 ID 不进入成品。示例只支持小文件与单仓区；多租户要明确把发起人、完整过滤条件和租户纳入请求身份。对于大量 ID，可采用有界暂存关系而不是放大 SQL；需另测吞吐。已上线旧表应先设计兼容迁移，不能把历史未知选择批量标为「全部」。

```sh
# 在独立 Python 环境中先安装 openpyxl==3.1.5
sh labs/mysql-shipment-header-page/verify.sh --frozen-export
```

2026-12-23，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46／InnoDB、openpyxl 3.1.5。[建表](frozen-export.sql) · [断言](verify_frozen_export.py)。以第三连接确认另一组勾选真的等待同一任务主键，提交后不同组返回冲突。同一组调换顺序、去掉重复再试返回原任务。XLSX 回读只含 101 的两行，共 550 分；另一仓的 103 不在文件。原价更新后，新任务为 1,000 分，原文件不变；空勾选只有表头。原全量冻结、发布竞争、回滚、跨进程读取和 5,001 行拒绝测试保留。

不接真实权限系统、下载网关、渠道 Mapper 或生产数据。参考 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [openpyxl 读写模式](https://openpyxl.readthedocs.io/en/3.1.3/optimized.html)。
