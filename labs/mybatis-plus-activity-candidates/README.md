# MyBatis-Plus＋MySQL：活动浏览和空候选不能走同一个分支

**解决什么业务问题？** 合成活动的上游已经搜索过，却一个候选 ID 也没找到。旧写法 `in(!ids.isEmpty(), "id", ids)` 会让空集合省掉整个 `IN`，本来该空的列表返回所有有效活动。

**建议怎么使用？** 在服务层保留两条明确的调用：`browse(now)` 和 `restricted(now, resolved)`。用同一个应用时间值传入两个窗口条件。显式候选为空直接返回空；非空才让 MyBatis-Plus 绑定 ID 并交给 MySQL 执行。上游失败或没有完成解析，不要传成空集合或改走浏览。

1. **依赖。** [运行脚本](verify.sh)锁定 MyBatis-Plus Core/Annotations 3.5.16、MyBatis 3.5.19 和 Connector/J 8.4.0；应用已有 Boot starter 时不用照抄这个独立启动器。MySQL 8.0.46 测试连接只走回环 TLS，用本次容器外隔离实例的 CA。
2. **入口。** [Java 示例](Verify.java)通过真实 `BaseMapper.selectList`。MySQL 存启用状态和毫秒时间；有效条件为启用、开始不晚于当前、结束为空或不早于当前。条件分组不可松成 `... AND end IS NULL OR end >= now`。这里沿用含结束边界的合成业务规则；实际活动是否含端点、测试类型的 0 是否可过滤、客户端时区转换，应在接入前确认。
3. **结果。** 正常浏览不带候选过滤；上游明确查空直接返回 0（分页时一起返回总数 0）；候选存在先按 ID 限制，再和现有活动条件取交集。这里没有加任何真实权限语义；若候选来自权限系统，认证、授权、失败响应和合并规则不能用一个普通筛选替代。

```sh
sh labs/mybatis-plus-activity-candidates/verify.sh
```

非 root Linux x86_64、Java 21（需源码运行支持及 keytool）、Python 3/pip、curl、dpkg-deb、sha256sum；固定摘要下载到临时目录，不用 Docker 或共享 Maven。2026-12-13 在 OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2 实测：

| 请求或数据 | 实际结果 |
| --- | --- |
| 旧条件式 `IN` + 空集合／明确请求浏览 | 两者分别为 `[101,102,106]` |
| 明确候选为空 | `[]`，入口不调用 Mapper；缺失结果拒绝 |
| 候选含重复 102、过期、未开始、停用、不存在 ID | 仅 `[102]`，无重复 |
| 无结束、截止恰为现在、开始恰为现在 | 101、102、106 均有效；过期 1ms 与未来 1ms 均未入 |
| 候选非空但与有效活动无交集 | 真实 SQL 成功返回 `[]` |

上述基础例程未接真实活动接口、上游查询、测试类型规则、分页插件、跨服务降级、鉴权或性能。分页插件另见[下架与快照对照](#consistent-page)。JVM 出现的网络接口探测警告不影响本例实际 SQL 断言；未测试生成式主键。[Wrapper 官方指南](https://baomidou.com/guides/wrapper/) · [官方实现](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/conditions/AbstractWrapper.java)。

<a id="consistent-page"></a>

## 分页总数与列表为什么不一致？

**解决什么业务问题？** 合成活动先由上游选出候选，再由 MySQL 过滤活动时间和启用状态。即使列表的候选过滤正确，漏装分页插件也可能返回全部命中项。另一种情况是统计时有两条，查询第二页之前恰好下架一条。

**建议怎么使用？** 需要同一响应自洽时，使用 [`Paging.restrictedPage`](Paging.java) 的短事务。允许用户看到更近的变化、也能接受总数暂时过期时，可以独立查询并在空页提示刷新。跨请求要求固定成员和顺序时，见[按版本读活动 ID](#activity-snapshot)。

### 在服务里接入

1. 先完成候选解析。解析失败单独报错，明确空集直接返回 `total=0` 和空列表，连 SqlSession 都不打开。校验页码从 1 开始，本例每页限制为 1–100 条。正常浏览仍用 [`Verify.browse`](Verify.java)，不把空候选改成浏览。
2. 独立 Java 示例在 `factory` 中向 MyBatis 注册 `MybatisPlusInterceptor`，添加 `PaginationInnerInterceptor(DbType.MYSQL)`，配置 `overflow=false` 和 `maxLimit=100`。项目已有拦截器时核对配置和执行顺序，避免重复注册。每次请求都新建 `Page`，用同一份候选 ID 和同一个毫秒时点，复用 [`Verify.active`](Verify.java) 的上架及起止条件，按唯一主键升序。
3. 用 `openSession(TransactionIsolationLevel.REPEATABLE_READ)` 开启本次请求的独立会话，由同一连接、同一非自动提交事务完成计数和列表两次普通读取。返回前结束事务。若使用框架托管事务，应由其管理生命周期，并检查传播方式、实际隔离级别及连接路由。本例未接 Spring。
4. 测试用的 `Trace` 只用于观察查询和插入并发操作。它在 MyBatis 的 `StatementHandler.query` 真正返回计数 2 后，由另一条 JDBC 连接下架活动 102，检查只修改一行并提交，再让列表查询继续。测试同时核对两条语句的连接身份、自动提交、隔离级别、候选与时间条件，以及列表的排序和 LIMIT。生产代码不需要这个测试拦截器或下架操作。

### 运行与证据

从仓库根执行。第一条回归原列表逻辑，第二条运行分页与两连接对照。

```sh
sh labs/mybatis-plus-activity-candidates/verify.sh
sh labs/mybatis-plus-activity-candidates/verify.sh --pages
```

本轮使用 macOS arm64 非 root 用户、JDK 21（含 javac、keytool）、Python 3 和 pip、curl、tar、shasum。需要访问 MySQL 官方下载、PyPI 和 Maven Central。[脚本](verify.sh)复用 [macOS 发行包校验](../mysql-commission-settlement/mysql-macos-env.sh)及[隔离服务启动器](../mysql-commission-settlement/verify.py)，[构造数据](run.py)只写本轮回环 TLS 实例。分页模式在基础四个 JAR 外使用 MyBatis-Plus Extension、jsqlparser、jsqlparser-common 3.5.16，JSqlParser 5.2 和 SLF4J API、Simple 1.7.36。独立运行需提供日志 API，已有日志实现的项目不必引入 Simple。

**2026-12-15 实测**，macOS 26.5 arm64、OpenJDK 21.0.5、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB、MyBatis-Plus 3.5.16、MyBatis 3.5.19、Connector/J 8.4.0。核对退出码为 0 和以下输出。`2/[102]` 表示总数为 2、本页 ID 列表为 `[102]`。

```text
PASS no plugin: page2 size=1 -> total=0 records=[101, 102], no LIMIT
PASS empty: total=0 records=[] no session; missing candidates or bad bounds rejected
PASS no intersection: COUNT only 0/[]; pages 2/[102], 2/[106], 2/[]
PASS RC transaction count=2 -> disable 102 committed -> page2=[]; fresh page2=1/[] page1=1/[101]
PASS RR auto-commit count=2 -> disable 102 committed -> page2=[]; fresh page2=1/[] page1=1/[101]
PASS RR transaction count=2 -> disable 102 committed -> page2=[102]; fresh page2=1/[] page1=1/[101]
```

| 对照 | 本次活动查询 | 结果 |
| --- | --- | --- |
| 未注册插件，候选 101、102，页码 2，每页 1 条 | 仅普通列表，无 COUNT 或 LIMIT | 仍返回两条，Page 的总数是初始值 0 |
| 候选为空 | 0 次 | 总数 0，不打开会话 |
| 只有已结束、未开始、停用或不存在的候选 | 仅 COUNT | 总数 0，列表空 |
| 重复 102、106 及无效候选，不含仍有效的 101 | 前两页各 COUNT 和 LIMIT，第三页仅 COUNT | 总数 2，依次为 102、106、空。102 恰好截止，106 恰好开始 |
| 计数后下架 102，候选 101、102 | COUNT、外部提交、LIMIT | 读已提交（RC）事务和可重复读（RR）自动提交都返回第二页空。RR 事务仍读到 102 |

每组下架后重新发起请求，第二页只执行 COUNT，保留总数 1 且不返回首页数据，第一页只有 101。恢复 102 后再测下一组。重复读取不会写业务表或冻结下一次请求的数据。RR 的旧快照不能证明活动此刻仍可参与，办理时仍需按当前条件核实。本组测试未覆盖真实上游、授权、跨请求翻页一致性、超大候选集合或线上性能。进程结束后清除临时 MySQL、证书库、JAR 和编译目录。

[分页插件指南](https://baomidou.com/plugins/pagination/) · [3.5.16 的 selectPage](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/mapper/BaseMapper.java#L462-L465) · [分页拦截器](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-jsqlparser-support/mybatis-plus-jsqlparser/src/main/java/com/baomidou/mybatisplus/extension/plugins/inner/PaginationInnerInterceptor.java) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [回到场景](../../docs/scenarios/activity-candidate-filter.md#consistent-page)

<a id="activity-snapshot"></a>

## 分三次请求看合成活动，怎样避免已看过的条目重复或漏掉下一条？

**解决什么业务问题？** 用户翻页期间，推荐服务改变候选、活动下架，甚至请求落到另一个服务实例。每个请求的计数和列表都可能正确，三次结果拼起来却和首屏命中的活动不一致。

**建议怎么使用？** 当产品允许用户短时间回看旧列表，需要固定成员、顺序和总数时，按首次查询保存一份有期限的有序 ID 清单。只对可信的小候选集使用。仅需一次响应自洽时选[分页插件与短事务](#consistent-page)，省去首次写入和定期清理。必须立即隐藏撤销内容时，应重新查询或整版失效，不宜直接展示旧页。

### 数据和接入位置

- 使用[建表脚本](snapshot.sql)在活动库一次性建立两张 InnoDB 表。`activity_view` 保存版本、查看人、筛选标识、页大小、总数和时限。`activity_view_item` 按版本和序号定位，版本内同一 ID 唯一。只关联版本头，活动本身下架不改写原来的顺序。示例的活动投影只有 ID，名称、图片和价格均未冻结。
- 在鉴权和候选解析后调用 [Snapshot.create](Snapshot.java)。查看人和筛选标识由服务端确定，示例中 `compose:asc:v1` 表示固定查询与排序约定。接入时应覆盖所有影响范围的参数及权限版本。每次请求重新核实权限，版本号不能当作授权凭据。使用服务端毫秒时间，约定时钟一致。
- 首屏最多接受 200 个输入 ID（重复也计入上限），每页 1–100 条。用 [Verify.restricted](Verify.java) 执行 MyBatis-Plus 候选交集查询，检查上架和时间，按唯一 ID 排序。明确查空仍保存总数 0，解析不可用则失败。表头和全部明细复用 SqlSession 的同一 JDBC 连接，写入完成后才返回首屏。直接调用 JDBC 不会自动把会话标记为有写入，显式使用 `commit(true)` 和 `rollback(true)`。
- 后续调用 `Snapshot.read`。单次请求在一个可重复读短事务中先核对版本头，再按序号读取，使用长整型计算偏移。每次响应后关闭会话。即使并发清理已提交，已读到头的同一读取事务仍能看见原行。到期时新请求直接拒绝，不依赖物理清理速度。由已有清理流程调用 `purge(now)`，按过期时间和版本顺序每次最多删 100 个头，外键级联删除明细，可重复执行。

[HTTP 测试入口](SnapshotHttp.java)在随机回环端口监听。它在服务端切换合成的候选、身份、时钟，客户请求只包含操作和路径。响应正文依次为版本、总数和本页 ID。示例成功时返回 `Cache-Control: no-store`。

| 操作 | 返回和处理 |
| --- | --- |
| `POST /views` | 201，创建新版本并返回首页。主动刷新也创建新版本，其他标签页继续用旧版本。 |
| `GET /views/{version}/{page}` | 200，页码从 1 开始，越界返回原总数和空列表。读响应丢失时重试同一地址。 |
| 非法页码或输入过大 | 400，修正请求。 |
| 查看人、筛选或页大小变化，版本不存在或已到期 | 404，客户端明确提示重新开始，不能把新一版拼到旧列表后。 |
| 上游不可用、数据库故障或请求页缺行 | 503。旧版读取不调用上游。缺行应停止使用该版本并排查，不能用实时结果填洞。 |

**重试边界**　首屏 POST 每次独立创建。回包丢失且没有版本号时，重发可能得到另一版，旧版到期回收。若创建前就要保证可用原键找回仍有效的首版，可参考[MySQL 首屏回执与并发复核](../mysql-activity-snapshot-receipt/README.md#receipt-waits)。该例用另一套表和整数版本，本 Java 接口未接入回执。写入中明确失败会回滚。提交结果不明时不能推断回滚。参与活动仍要重验当前资格、库存和时间，列表快照不预留名额。

### 运行及核对

从仓库根执行。第一条运行新方案，后两条回归原列表与分页。非 root macOS arm64、JDK 21（含 javac、keytool、jdk.httpserver）、Python 3 和 pip、curl、tar、shasum。[脚本](verify.sh)下载并校验临时依赖，[启动器](run.py)构造独立的 MySQL 回环 TLS 实例及数据。新方案使用基础的四个 JAR，无需分页插件。

```sh
sh labs/mybatis-plus-activity-candidates/verify.sh --snapshot
sh labs/mybatis-plus-activity-candidates/verify.sh
sh labs/mybatis-plus-activity-candidates/verify.sh --pages
```

2026-12-15 在 macOS 26.5 arm64、OpenJDK 21.0.5、MyBatis-Plus Core 与 Annotation 3.5.16、MyBatis 3.5.19、Connector/J 8.4.0、MySQL 8.0.46 InnoDB、CPython 3.13.7、PyMySQL 1.1.2 上实测。核对首条命令退出码 0、以下十行以及 `temporary instance removed`。

```text
PASS rollback: third item rejected after two inserts, 0 headers and 0 items
PASS parallel: two clients, distinct versions, other listener reads tail [106] and first [102]
PASS delisting: fixed clock and candidates, [101, 102, 106] becomes [101, 106]
PASS live: reselect gives [101, 104, 106] then [104], offsets would show [104] then []
PASS HTTP: original 3 [101] [102] [106], refresh 1 [104], old page 2 replayed
PASS current: old 102 still listed, current enabled/window check excludes it
PASS scope: wrong viewer/filter/size or missing version 404, old page survives upstream failure
PASS empty: saved total 0, later candidates cannot widen it; 201 input IDs rejected
PASS expiry: 404 at cutoff, purge 1 then 0, in-flight RR sees [106], refresh survives
PASS damaged: missing item returns 503, no version switch, final counts 0/0
```

1. 首屏使用合成时刻 T，命中 101、102、106，每页一条。关闭第一个监听器，重建服务和会话工厂。在 T 固定候选，仅下架 102，实时结果少了 102。在 T+1ms 和 T+2ms 两次替换候选，实时重查得到两组不同 ID，按相同偏移会取到 104 和空页。实际 HTTP 旧版第二、三页仍是 102 和 106，刷新只剩 104。当前有效性查询排除 102，未执行真实参与动作。
2. 两个客户端同时发起刷新，分别经两个监听器提交。互读版本得到各自的尾页和首页。只在客户端同步出发，未断言数据库锁等待。触发器另在第三行写入前确认已写入两行并主动拒绝，另一连接核实头、明细均为 0。
3. 以创建时间起五分钟为失效点，不含终点。两条数据库连接控制清理时序，第一条在截止前 1ms 读头，第二条按截止时刻删除，第一条仍读到 106。新请求收到 404，较新版本仍可用。故意删除新版本的一条明细得到 503。最后核对两表均为空。

**未覆盖**　未接真实上游、鉴权和自动清理调度，未验证整机重启、跨主机时钟偏差、主从延迟、超大候选集、提交断线和性能。只检测所请求页的序号完整性，无法据此证明所有 ID 未被人为改写。

[Wrapper 排序与 IN](https://baomidou.com/guides/wrapper/) · [3.5.16 BaseMapper](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/mapper/BaseMapper.java) · [官方查询示例](https://github.com/baomidou/mybatis-plus-samples/blob/master/mybatis-plus-sample-quickstart/src/test/java/com/baomidou/mybatisplus/samples/quickstart/QuickStartTest.java) · [MyBatis 强制提交](https://mybatis.org/mybatis-3/java-api.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [外键级联](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html) · [JDK 21 HTTP 服务](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpServer.html) · [回到活动场景](../../docs/scenarios/activity-candidate-filter.md#activity-snapshot)
