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

未接真实活动接口、上游查询、测试类型规则、分页插件、跨服务降级、鉴权或性能。JVM 出现的网络接口探测警告不影响本例实际 SQL 断言；未测试生成式主键。[Wrapper 官方指南](https://baomidou.com/guides/wrapper/) · [官方实现](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/conditions/AbstractWrapper.java)。
