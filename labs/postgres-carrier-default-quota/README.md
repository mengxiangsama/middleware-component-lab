# PostgreSQL NULLS NOT DISTINCT：承运商只能有一条全局默认配额

## 这个组件在项目中解决什么问题

发货配额按承运商与仓区配置。业务定义 NULL 仓区是「全局默认」，不是「来源未知」。同一个承运商重复导入默认规则时，普通 UNIQUE 允许两条 NULL 行，UPSERT 不会进入更新分支，读取默认结果就变成多条。目标是每个承运商只有一条全局默认，且仓区规则仍独立。

## 怎么使用

1. PostgreSQL 15 及以上，在业务明确把 NULL 当作一种具体作用域时，定义 `UNIQUE NULLS NOT DISTINCT (carrier, warehouse)`。承运商标识必填；实际业务若把 NULL 表示未知，先决定是否允许多个未知，不能直接照用这个约束。
2. 导入用 `INSERT ... ON CONFLICT (carrier, warehouse) DO UPDATE ...`，冲突约束匹配后全局默认也会走更新。已有数据先用分组找重复，按业务确认保留记录，再添加约束。示例只演示查到当前配置，不处理异步写的版本顺序或线上加索引锁预算。
3. [验证](verify.py)使用隔离的 PostgreSQL 单节点和 psycopg。脚本 Linux x86_64 非 root，需 Python、pip、curl、unzip、tar；下载及实例都在临时目录。

```sh
sh labs/postgres-carrier-default-quota/verify.sh
```

Debian 13 x86_64 / PostgreSQL 17.8 / psycopg 3.3.2 实跑。两次写同一承运商的默认 12→18：普通约束下两条都存在；新约束下独立连接只读到 A 全局 18，A 东仓 6，B 全局 5；再直接写同样的 A 全局，服务端返回 23505。只验证临时库写入与读回，不涉及生产数据、约束在线迁移或跨进程顺序。

[PostgreSQL Unique Indexes](https://www.postgresql.org/docs/17/indexes-unique.html) · [INSERT / ON CONFLICT](https://www.postgresql.org/docs/17/sql-insert.html) · [上游索引回归测试](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/regress/sql/create_index.sql)
