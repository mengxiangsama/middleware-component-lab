# 订单表加列后，怎样回填并换读而不被旧实例写错？

**解决什么问题？** 订单想把旧的履约数字码改成明确的发货方式。加列成功后，回填任务先读到「快递」，旧服务随后改成「自提」，任务却把旧的快递写回新列。如果只查新列有没有 NULL，即使填满也会误把自提单送进快递队列。

**建议怎么使用？** 迁移期只认旧列为源。旧实例还没有统一升级时，可以在同一个 MySQL 表内用 BEFORE INSERT／UPDATE 触发器按当前旧值维护新列，再让分批任务补未迁移记录。切读前比较逐行内容和缺列数，不能只查进度或非空率。切读后旧列及同步逻辑先保留，回退读路径不需要回滚业务写入。

## 上线顺序

1. 先确认旧码的映射和未知值口径。上线前确认旧写入使用显式列名，避免无列名的 INSERT 因新增列改变参数数目；确认旧读取不依赖 SELECT * 的列位置。例中 1=快递、2=自提、旧 NULL=业务未知；新列 SQL NULL 保留给「尚未回填」。未知值不应默认走快递。新增列与安装触发器是独立 DDL，不将它们当成一个普通事务；安装两条后才开始全表补扫。
2. 旧服务、新服务、批量脚本在过渡期都**写旧列**，MySQL 在同一次写入中维护新列。触发器只在这个表上投影当前值，不能替代业务审批。上线前清点现有触发器及顺序、权限、复制、在线 DDL 等能力。只要某种写法绕过同步，就不能切读。
3. 回填只缓存候选主键，不缓存旧值。单批短事务，按 ID 更新时从同一行的当前列换算，带 `mode_v2 IS NULL` 防止覆盖已接手记录。遇锁超时，重试整批；中断后补查缺列直到核对通过。批量枚举不能替代一致性检查，也不能用游标保证旧写入已被同步。
4. 切读门槛同时检查未填和逐行不一致，并核对快递、自提、未知订单集合。保持触发器开启，先小流量切读；失败改回读旧列。回填后的字段不接受应用独立纠正。只有确认旧写入方退休、设计新列主写并完成单独验收后，才能考虑删旧列或触发器。

**替代做法：** 若所有写入端都能先升级，同一事务内双写旧列和新列也可避免引入触发器，但要证明旧实例、离线导入和补偿任务均已覆盖；只让一部分新实例双写不够。若只是查询展示且不需要独立存储或后续写入新格式，可考虑直接从旧列计算，避免回填和双写。此处未验证这些替代路径。

## 最小运行

Linux x86_64 非 root；Python 3 与 MySQL Community 8.0.46，驱动 PyMySQL 1.1.2。仓库脚本按固定版本启动临时实例，只绑定回环地址。

```sh
sh labs/mysql-order-mode-backfill/verify.sh
```

见[表、触发器与断言](run.py)：坏对照三行都非空，但有一张自提单被错误标成快递；正确路径见真实 InnoDB 等锁，旧写先把订单 10 转成自提，迟到批次更新 0 行。回填期间又插入一个编号更小的订单，仍能被同步；另测双列随事务回滚、重跑无改动及业务未知字段。最终逐单核对 4 行，0 未填、0 不一致。

实测：2026-12-24 北京时间 01:00，OpenAI 托管 Linux、Python 3.12.16、MySQL 8.0.46；合成订单。未运行生产切读、迁移框架、权限、主从、索引压力或最终删旧列。即使支持 INSTANT，加列仍可能等待元数据锁，参见[订单表加列实验](../../docs/scenarios/order-schema-online-migration.md)。

[MySQL 触发器语法](https://dev.mysql.com/doc/refman/8.0/en/trigger-syntax.html) · [InnoDB 在线 DDL 支持范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-operations.html) · [PyMySQL 1.1.2](https://github.com/PyMySQL/PyMySQL/tree/v1.1.2)

### 实测输出节选

```text
MySQL 8.0.46
old snapshot: no NULL, but one wrong order; cutover rejected
old writer won lock: stale batch updated 0 rows; order 10 stays PICKUP
new order behind cursor included; rollback leaves both unchanged; 4 rows, 0 missing, 0 mismatched
```
