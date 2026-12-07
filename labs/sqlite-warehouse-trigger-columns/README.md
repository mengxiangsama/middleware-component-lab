# SQLite 库存审计：别只检查触发器是否创建成功

## 这个组件在项目中解决什么问题

门店收到出库或盘点更正后，用 SQLite 在同一笔事务写入库存与变更审计。一次迁移把 `UPDATE OF available` 拼错，建表仍成功，库存从 8 改到 6，审计却没有一条。验收的目标是 6 → 0 留下一条审计，备注或同值更新不增加审计，回滚也不留下假记录。

## 怎么使用

1. 用 Python 3.12 自带的 `sqlite3`，不依赖第三方包；生产迁移在写入库存的库内同时创建审计表和触发器。
2. 使用 [示例 DDL](verify.py) 的 `AFTER UPDATE ON stock`，用 `WHEN OLD.available IS NOT NEW.available` 判断真实变化。SQLite 会忽略 `UPDATE OF` 后不存在的列名；如果必须按列限触发，要加非空效果验收，而不只检查 `sqlite_schema`。SQLite 的 `IS NOT` 也能明确比较 NULL，示例库存字段本身是 NOT NULL。
3. 应用只提交库存 UPDATE；触发器在同一事务写 sku 与前后件数。不在触发器推外部消息，也不要把坏迁移期间漏掉的审计视为自动补齐。

```sh
python3 -B labs/sqlite-warehouse-trigger-columns/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.53.1 实跑。由第二个连接读已提交结果：拼错时库存 6、审计 0；备注和同值更新后审计仍 0；更正到 0 后核对唯一审计 `('SKU-0042', 6, 0)`。下一次更新在写连接产生第 2 条审计，但回滚后外部仍见 0 件、1 条审计。仅验证单文件迁移与审计，未验证并发吞吐、历史回填或消息投递。独立临时目录自动释放。

[SQLite CREATE TRIGGER](https://sqlite.org/lang_createtrigger.html) · [官方 trigger 测试](https://github.com/sqlite/sqlite/blob/master/test/trigger1.test) · [Python sqlite3](https://docs.python.org/3.12/library/sqlite3.html)
