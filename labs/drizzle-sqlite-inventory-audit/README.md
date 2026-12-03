# Drizzle ORM 与 SQLite 一起提交库存扣减和审计

仓库的 Node.js 服务受理发货申请时，一次预留需要扣减可用库存，并写入同一张发货单的审计记录。把两条写入交给 Drizzle 的事务，并由 SQLite 执行库存条件和审计表主键约束，可以避免库存变了、审计却没记上的情况。

## 接入项目

1. 用 `sqliteTable()` 定义库存和审计表的字段，再用 `drizzle(connection)` 接入 better-sqlite3 连接。示例的 SQL 建表语句在测试里，`$inferInsert` 和 `$inferSelect` 从 Drizzle 表定义推导 TypeScript 类型。
2. 调用 `reserveStock(db, { eventId, sku, quantity })`。通过带 `available >= quantity` 条件的 `UPDATE` 检查并扣减库存，使用 `RETURNING` 获取扣减后的值。零行更新会中止事务。
3. 用同一个 `tx` 写入审计表。审计 ID 冲突时保留 SQLite 原始错误，事务回滚本次扣减。
4. 通过 `stockView(db, sku)` 只查询货号和可用量。Drizzle 从这两个字段推导返回类型。

事务和投影在 [inventory.ts](inventory.ts)，测试通过第二条只读连接检查最终写入结果。

## 本地验证

在 Node.js 22.16.0、Drizzle ORM 0.45.4 和 better-sqlite3 13.2.0 内置的 SQLite 3.54.1 上实测。测试结束后自动移除临时数据库。

```bash
cd labs/drizzle-sqlite-inventory-audit
npm ci --ignore-scripts --no-audit --no-fund
npm run check
npm test
```

| 操作 | 实测结果 |
| --- | --- |
| `shipment-101` 预留 3 件 | 可用量从 10 变为 7，提交 1 条审计记录 |
| 重放相同的审计 ID | SQLite 返回主键冲突，可用量仍为 7，审计仍为 1 条 |
| `shipment-102` 预留 8 件 | 库存条件拒绝写入，可用量仍为 7，审计仍为 1 条 |

## 官方参考

- [Drizzle SQLite 连接](https://orm.drizzle.team/docs/sqlite/get-started-sqlite)
- [Drizzle 事务](https://orm.drizzle.team/docs/transactions)
- [Drizzle 字段投影](https://orm.drizzle.team/docs/select#partial-select)
- [SQLite RETURNING](https://www.sqlite.org/lang_returning.html)
