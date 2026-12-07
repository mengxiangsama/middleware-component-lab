# PostgreSQL：给发货件数加约束，先挡新坏数据再补历史

## 这个组件在项目中解决什么问题

旧批次有一条待核实的运单，件数为 0。要上线“件数必须大于 0”的规则，但不能因为历史数据不合规而继续让新记录写入 0。目标是分阶段迁移：先阻止新坏写入，保留历史待核对，再验证整个存量。

## 怎么使用

1. 先确认业务允许的定义并找到旧坏数据。这里 `units` 已为 `NOT NULL`，新增规则只检查正数。若旧数据仍在调查，可先以 `NOT VALID` 安装约束：

```sql
ALTER TABLE shipment
  ADD CONSTRAINT positive_units CHECK (units > 0) NOT VALID;
```

2. 安装成功仍要实测新写入。旧行现在还能读到，`pg_constraint.convalidated` 为 false；新写 0 会被拒绝。旧值未修复时，不把这一步记成「全量已合规」。
3. 按可靠业务记录修复历史，再运行 `ALTER TABLE shipment VALIDATE CONSTRAINT positive_units`。检查目录状态与明细、件数，无依据不要自动猜金额或件数。

```sql
SELECT convalidated
FROM pg_constraint
WHERE conrelid = 'shipment'::regclass AND conname = 'positive_units';
```

从仓库根目录执行。准备 Linux x86_64 非 root、Python 3/pip、curl、unzip、tar/xz 和 sha256sum，脚本仅下载和运行临时 PostgreSQL：

```sh
sh labs/postgres-shipment-check-not-valid/verify.sh
```

在 Debian 13 x86_64、PostgreSQL 17.8 与 psycopg 3.3.2 实测：另一连接看见存量 0，但新写 0 返回 SQLSTATE 23514，合法 2 件成功；初次 `VALIDATE` 失败且目录仍 false。把已知合成单 000021 核实为 3 件后，验证通过，独立连接见 3/5/2 共 10 件，且新 0 仍拒绝。只验本地数据库的 DDL 和两个连接，不是锁时长、表扫描负载或线上迁移估算。上生产先评估锁、超时与历史修复脚本；`NOT VALID` 不是无锁操作。

参考：[PostgreSQL ALTER TABLE](https://www.postgresql.org/docs/17/sql-altertable.html) · [约束目录](https://www.postgresql.org/docs/17/catalog-pg-constraint.html) · [PostgreSQL 17 官方回归示例](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/regress/sql/alter_table.sql)
