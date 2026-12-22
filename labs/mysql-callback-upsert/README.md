# MySQL 补写运费时保留已有发货记录

## 在项目中解决什么问题

承运商补发一条原运单的运费回调时，发货服务用外部运单号定位已有记录。运费可以更新，原主键、运营人员的备注和已有签收单需要保留。这个实验用相同的数据变化比较 `REPLACE` 和 `INSERT ... ON DUPLICATE KEY UPDATE`，并检查数据库触发器记录了哪些操作。[REPLACE](https://dev.mysql.com/doc/refman/8.4/en/replace.html) · [ON DUPLICATE KEY UPDATE](https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html)

## 怎么使用

1. 为外部运单号设置 `UNIQUE`，业务主键由 MySQL 生成。用 [schema.sql](schema.sql) 建表、审计触发器和两笔初始数据。两笔运费都是 1,000 分，人工备注都是 `REVIEWED`。每笔都有关联签收单，通过发货主键和 `ON DELETE CASCADE` 外键关联。
2. 用 [replay.sql](replay.sql) 把两笔运费都改为 1,200 分。上游只提供运单号和运费。第一笔用 `REPLACE`，冲突时以新记录替换旧记录。第二笔明确只更新运费。

   ```sql
   INSERT INTO shipments (source_no, freight_cents)
   VALUES ('upsert-101', 1200) AS incoming
   ON DUPLICATE KEY UPDATE freight_cents = incoming.freight_cents;
   ```

3. 比较前后主键、备注和三类触发器记录，再按原主键检查签收单。使用 MyBatis 时，Mapper 用参数绑定执行这条 SQL，唯一键与审计规则由 MySQL 执行。上游事件可能乱序时，还需按业务事件版本决定是否覆盖当前运费。[触发器](https://dev.mysql.com/doc/refman/8.4/en/trigger-syntax.html) · [外键级联](https://dev.mysql.com/doc/refman/8.4/en/create-table-foreign-keys.html)

## 怎么运行和验证

准备 Docker、OpenSSL 和可拉取镜像的网络。在仓库根目录运行。脚本使用固定镜像摘要的 MySQL 8.4.13，临时容器禁用外部网络与二进制日志，结束后清理容器和匿名数据卷。[MySQL 官方镜像](https://hub.docker.com/_/mysql)

```sh
sh labs/mysql-callback-upsert/verify.sh
```

| 补写方式 | 主键 | 运费 | 人工备注 | 补写产生的审计 | 原签收单 |
| --- | --- | ---: | --- | --- | --- |
| `REPLACE` | 改变 | 1,200 分 | 列默认值 `UNREVIEWED` | 删除旧记录、插入新记录 | 被外键级联删除 |
| `ON DUPLICATE KEY UPDATE` | 保留 | 1,200 分 | 保留 `REVIEWED` | 更新旧记录 | 保留 |

本例用单一外部编号冲突和一套测试触发器观察两种写法。实际外键动作取决于约束定义，采用 `RESTRICT` 时，已有子记录会拒绝父行删除。核对业务字段时，也要检查关联记录和依赖审计事件的下游。

2026-12-03 在 macOS 26.5 ARM64、Docker Engine 27.3.1 和 MySQL 8.4.13 上实测。两笔均写为 1,200 分。对比结果与表中一致，审计记录中的主键也与各自对应的新旧记录匹配。

<a id="tracking-null-jdbc"></a>

## 清空运单号：修订推进与通知不能共用一个更新行数

**解决什么问题？** 修订 8 明确撤销运单号，修订 9 仍然为空，迟到的 7 不应复活旧号。用 SQL `tracking <> NULL` 会使第一次清空就漏掉；把 Connector/J 的更新行数当作通知信号，连接参数不同甚至会对写回原值给出不同判断。

**怎么用？** 导入端先区分没带字段（不进这个更新入口）与明确清空（传 SQL NULL）。MySQL 按店铺和发货单锁定当前状态。老修订忽略，同版同值是重放，同版不同值是冲突。接受新修订时即使值相同也推进版本，防止旧值后来覆盖；只有实际发生变化才在同一事务写待发记录。这段 Java 用 `Objects.equals` 比较含 NULL 的新旧值。提交成功前不发通知；由另一个投递端读取已提交 Outbox。缺字段需要推动独立水位、分字段版本或补丁合并时，要先订业务协议，不照搬整字段修订。

```sh
sh labs/mysql-commission-settlement/verify.sh --tracking-jdbc
```

[Java 源码与数据核对](VerifyTrackingJdbc.java)；依赖 Java 21（含单文件编译模块及 keytool）、Linux x86_64 非 root、Python 3、网络，复用隔离 MySQL 启动器和 TLS。2026-12-23 托管 Debian 13 x86_64，OpenJDK 21.0.13.1／Connector/J 8.4.0／MySQL 8.0.46。两个连接设置下，错误的 NULL 比较都更新零行，写回旧号分别返回 1 和 0；正确路径均停在修订 9 且运单号为空，独立连接只读到修订 8 的一条待发记录。只验证数据库，不包含生产回调联调、实际投递、并发重试或业务签收。

官方参考：[MySQL 比较运算符](https://dev.mysql.com/doc/refman/8.0/en/comparison-operators.html) · [Connector/J 更新行数属性](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-connection.html#cj-conn-prop_useAffectedRows)。
