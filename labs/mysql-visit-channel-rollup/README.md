# MySQL WITH ROLLUP：首页访问看板区分未知渠道和全部渠道

## 这个组件在项目中解决什么问题

首页拆成 App、Web、未知渠道。有人用 App 和 Web 都访问过，也有事件没带渠道。原 SQL 给渠道小计和总计都输出 NULL，前端把未知当成全部；另一种做法把各渠道登录人数相加，得到 4 人，实际只有 2 人。预期是真实未知渠道继续显示，顶部只算选中范围内的不同登录会员，未登录只计次数。

## 怎么使用

1. MySQL 8.0（例程按 ROLLUP 结果排序要求至少 8.0.12），InnoDB。先按已授权店铺及 UTC 半开时间窗筛首页事件。例程事件键按店铺唯一，写入防重在采集端实现，不能把上报重投认作多次真实访问。
2. 在看板数据集使用 [report.sql](report.sql)：按原渠道 `GROUP BY channel_code WITH ROLLUP`，用 `GROUPING(channel_code)` 标记行类型。**标记 1** 才是选中范围的汇总；**标记 0 且渠道 NULL** 才是真未知。保留机器行类型，不靠“全部”显示文本做判断。
3. 首页访问次数用 `COUNT(*)`，未登录次数单列，登录人数在每个分组用 `COUNT(DISTINCT member_id)`。顶部拿汇总行，不用明细 UV 相加；表格仅用明细行，避免将汇总和明细重复加到总 PV。多个店铺同时统计则另定会员唯一域，不能直接套此单店 SQL。
4. 渠道筛选如果在聚合前，汇总也只覆盖所选渠道。如果界面希望明细筛选但顶部不变，按另一口径查顶部并写清标签。没有事件时示例返回零行，不能据此证明采集完成；独立有覆盖凭证才能区分业务零和缺数据。

准备 Linux x86_64 非 root、Python 3 / pip、curl、dpkg-deb；在仓库根运行：

```sh
sh labs/mysql-visit-channel-rollup/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-visit-channel-rollup/verify.sh
```

**2026-12-20 实测**：Debian 13 x86_64 / Python 3.12.16 / MySQL 8.0.46 / PyMySQL 1.1.2。两种模式均通过。未知渠道是 2 次、1 个登录用户、1 次未登录；汇总是 7 次、2 人、2 次未登录。渠道登录人数直接相加等于 4，是错误口径。只筛未知时汇总变为 2 次、1 人；另一店隔离，右端时刻排除，无数据不生成汇总。仅合成首页事件、单店查询，不含 Quick BI、埋点链路、实际用户或性能压测。

参考：[MySQL ROLLUP 与 GROUPING](https://dev.mysql.com/doc/refman/8.0/en/group-by-modifiers.html) · [MySQL 8.0.46 官方示例测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/olap.test)。
