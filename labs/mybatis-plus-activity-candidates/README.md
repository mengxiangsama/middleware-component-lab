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

**建议怎么使用？** 需要同一响应自洽时，使用 [`Paging.restrictedPage`](Paging.java) 的短事务。允许用户看到更近的变化、也能接受总数暂时过期时，可以独立查询并在空页提示刷新。每次都要求跨请求固定顺序和内容时，需要另外设计数据版本或快照。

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

每组下架后重新发起请求，第二页只执行 COUNT，保留总数 1 且不返回首页数据，第一页只有 101。恢复 102 后再测下一组。重复读取不会写业务表或冻结下一次请求的数据。RR 的旧快照不能证明活动此刻仍可参与，办理时仍需按当前条件核实。测试未覆盖真实上游、授权、跨请求翻页一致性、超大候选集合或线上性能。进程结束后清除临时 MySQL、证书库、JAR 和编译目录。

[分页插件指南](https://baomidou.com/plugins/pagination/) · [3.5.16 的 selectPage](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/mapper/BaseMapper.java#L462-L465) · [分页拦截器](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-jsqlparser-support/mybatis-plus-jsqlparser/src/main/java/com/baomidou/mybatisplus/extension/plugins/inner/PaginationInnerInterceptor.java) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [回到场景](../../docs/scenarios/activity-candidate-filter.md#consistent-page)
