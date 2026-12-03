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
