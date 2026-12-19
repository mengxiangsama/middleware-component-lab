# MySQL 首付日报：重算失败不能清空上一版

## 这个组件在项目中解决什么问题

补录支付后，需要重算 12 月 1 日首付日报。旧报表上商城 1 人、抽赏 2 人，12 月 2 日商城 9 人。导入暂存表如果把 12 月 1 日商城重复算了两次，本轮应失败，读者仍能看上一版。MySQL InnoDB 可在同一事务里按日期替换明细，并一起提交成功回执；`TRUNCATE TABLE` 是会隐式提交的 DDL，不是可回滚的批量删除。

## 怎么使用

1. 需要 MySQL 8.0、InnoDB 报表表和回执表。接在日汇总发布器，先从已核对的输入生成稳定的暂存版本，确认目标日期、渠道及完整性。唯一键用「日期＋渠道」。有效零生成明细行，资料没到和零不是一回事。
2. 小范围、单发布者时，在一个连接上执行以下步骤。示例固定日期、批准版为 3；实际用驱动参数。检查插入行数与已批准渠道集合一致后才写成功回执。任一步失败就 `ROLLBACK`，不在事务里执行 DDL，不用 `INSERT IGNORE` 吞掉重复。
3. 看板从报表表读已提交结果。发布前后用独立读连接核对目标日、相邻日和回执。并发发布防旧盖新、长报表固定版本时，改用[按代次与指针发布](../mysql-first-payment-backfill/README.md#publish-generation)。

```sql
START TRANSACTION;
DELETE FROM report WHERE day_on = '2026-12-01';
INSERT INTO report (day_on, channel, people)
SELECT day_on, channel, people FROM staging
WHERE revision = 3 AND day_on = '2026-12-01';
-- 业务校验通过后再写成功回执；出错执行 ROLLBACK。
INSERT INTO receipt (run_id, state) VALUES ('approved', 'COMPLETE');
COMMIT;
```

## 怎么核对结果

在 Linux x86_64 准备 Python 3、pip、curl、dpkg-deb 和下载网络，从仓库根运行。脚本按仓库已有夹具校验 MySQL 包摘要，启动临时回环 MySQL，退出时停止实例并清理。本例故意截断的是**新建临时库**的合成报表，不要在共享库运行反例 SQL。

```sh
sh labs/mysql-first-payment-truncate-boundary/verify.sh
```

Debian 13、MySQL 8.0.46、Python 3.12.16、PyMySQL 1.1.2 实测：

| 路径 | 独立连接核对 |
| --- | --- |
| 开事务写 STARTED，再 TRUNCATE，重插遇到重复键 1062 后回滚 | 两天仍为空，STARTED 已提交 |
| 按天 DELETE 再导入，同样的重复键失败 | 回滚保住目标日商城 1/抽赏 2，次日商城 9，没有回执 |
| 按天 DELETE 再导入正确版本 | 提交前读者仍是旧值；提交后商城 0/抽赏 3，次日仍 9，同批只有 COMPLETE |

验证范围为单实例、小表、一个发布者和独立读连接。验证的是提交边界，未验证真实支付、暂存来源、生产恢复、Quick BI、并发发布或客户端断线后的重试。

[MySQL 8.0 隐式提交](https://dev.mysql.com/doc/refman/8.0/en/implicit-commit.html) · [TRUNCATE TABLE](https://dev.mysql.com/doc/refman/8.0/en/truncate-table.html) · [上游 TRUNCATE 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/truncate.test)
