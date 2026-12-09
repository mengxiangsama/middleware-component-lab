# MySQL：仓区配额整版发布，请求只读一版

**解决什么业务问题？** 东仓一次最多拣 12 件、西仓 30 件。运营同时调整为 18 和 24；同一次调度决策不能用旧东仓的 12 和新西仓的 24，发布失败也不能将东仓退回全局默认 80。

**建议怎么使用？** 若后台本来就用同一 MySQL 管理多个仓的配额，发布端校验整包，写只追加的版本与明细，同事务切换唯一的活动版本。调度请求入口只取一次版本 ID，再按该 ID 读所需明细。校验不通过不发布；冷启动无活动版本、或该版本缺所需仓时，停止该决策并告警。

## 最小接入

1. 在 MySQL 8.0 建三张 [InnoDB 表](schema.sql)：`quota_revision` 存版本，`warehouse_quota` 用 `(revision, warehouse)` 存不可变明细，`active_quota` 的单行指向活动版本。应用约束是发布后不更新明细；外键保证引用有效，但不代替完整仓集合校验和发布权限。
2. 在运营后台发布接口开启短事务。按权威仓清单检查遗漏、重复和范围，使用 `SELECT ... FOR UPDATE` 锁活动行，与管理员打开编辑页时看到的版本比较。若不符，拒绝并提示重新加载，不直接重放旧请求。写入候选版本全部明细、更新指针再提交；任何一步失败都完整回滚。[写入步骤](verify.py)在 `stage()`。
3. 在 Java 拣货或派单入口先读活动版本，再把版本作为参数传给 Mapper。不要在循环中重复查活动指针。此例数据库查询如下；如把整版读成一个不可变对象，在整个请求中复用该对象。测试跑的是 PyMySQL 直连，不声称已验证 Java Mapper。

```sql
SELECT revision FROM active_quota WHERE slot = 1;
SELECT max_units FROM warehouse_quota WHERE revision = ? AND warehouse = ?;
```

管理接口若在提交时断线，先查权威库确认发布结果；本例未实现发布请求幂等号，无法仅凭客户端异常判断是否已提交，不自动重发。被请求固定的旧版本不能提前删除；上线要把保留期覆盖在途请求，按需另设计清理和缓存键。若涉及已锁定的真实拣货量，不把此读配置方案当作库存预留或实时扣减额度。

## 运行并核对

Linux x86_64、非 root、Python 3、curl、dpkg-deb 和出网下载。脚本复用仓内 MySQL 测试启动器，下载 MySQL **8.0.46**、libaio 与 PyMySQL **1.1.2** 到独立目录，启动回环 TCP/TLS 实例，不需要外部账号或 Docker：

```sh
sh labs/mysql-warehouse-quota-revision/verify.sh
```

| 场景 | 验收 |
| --- | --- |
| 冷启、缺仓、重复仓、越界、布尔值 | 冷启无活动版拒绝；四种无效发布及读取未知仓均拒绝，不回退到 80 |
| 已写候选且切换指针、提交前故意失败 | 独立连接只能读到 v1 12/30；回滚后无 v2 指针或明细 |
| 两位管理员基于 v1 发布 | 从 MySQL `performance_schema` 观察到第二位等首位的锁；首位成功后，第二位重新校验并拒绝，不生成 v3 |
| 请求跨越发布 | 同一 READ COMMITTED 事务两次查活动指针的对照得到混搭 12/24；固定 v1 读到 12/30，新请求 v2 读到 18/24 |

2026-12-09，Dot 托管 Debian 13 x86_64，CPython 3.12.16。验证了真实 MySQL 单实例的写入事务与跨连接读取，使用合成配额；未验证副本延迟、缓存刷新、旧版本回收、Java 服务、故障切换、提交响应丢失、生产仓或实际调度。若部署只使用配置文件，继续采用[文件解析和候选快照](../../docs/scenarios/warehouse-quota-reload.md)方案，不必为此加数据库。

官方资料：[MySQL 8.0 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL Server 8.0.46](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。
