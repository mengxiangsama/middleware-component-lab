# 复制 SKU：19 位 ID 要精确，条码重名不猜哪条报价

**解决什么业务问题？** 商城想把指定 SKU 复制为另一用途，固定把原 ID 加 10。前端若先把 19 位 ID 转成 JavaScript Number，加 10 可能毫无变化；同一条码也可以对应不同 SPU 或渠道报价，不能替代源 ID。

**建议怎么使用？** 如果只确认编号、接受写入时的价格，使用本节。若确认的是预览价格和来源，选择[按预览复制](#reviewed-copy)。输入按租户授权的原 SKU ID 列表，以十进制字符串传输，在转换层用 BigInt 加 10 并检查 MySQL 有符号 BIGINT 上限。先展示映射和条码候选，再确认写入；写入仍由 MySQL 核对主键、原 SKU 及批次回执。只要有目标冲突，整批回滚，不覆盖原记录。新系统若不要求固定偏移，直接生成新 ID 并保存原→新映射，避免偏移碰撞；本实验仅验证固定偏移。

1. 预览：`printf '%s\n' '["2000000000000000001","2000000000000000257"]' | node labs/mysql-sku-copy/plan.mjs`。输出 JSON 数组，每个元素一组原 ID 和目标 ID。按条码查出多条，要求显式选择源 SKU，或使用外部平台正式、带店铺范围的商品/规格 ID 绑定，不挑第一条。
2. 写入：用 [表结构](schema.sql) 和 [事务及断言](verify_copy.py)。目的键命中但没有同一操作的回执，就当冲突；同操作同映射重放返回原结果，改范围拒绝。本例明确约定新行 SPU 留空、类型 1、礼品价等于原商城价；真实复制应先确认字段规则。映射预览不冻结源价格，示例以事务内值为准；需要按预览内容导入时见下节。两个入口均未实现生产审批。
3. 在 Linux x86_64 或 macOS arm64 上以非 root 用户运行 `sh labs/mysql-sku-copy/verify.sh`；依赖 Node.js（实测版本见各节）、Python 3.8+、PyMySQL 1.1.2、MySQL 8.0.46。脚本只启动隔离 MySQL，并由验证器调用 Node 完成计划。

2026-12-15，Linux x86_64、Node.js 24.24.0、Python 3.12.16。两个合成 ID 在浮点对照都加不动。精确映射分别得到 `2000000000000000011` 和 `2000000000000000267`，真实 InnoDB 读回一致。同条码两条原记录均保留；末条目标已占用时，首条新增和回执均回滚。清除测试冲突后，两条恰好写一次；同号重放不新增、改列表冲突、另一租户不受影响。数值输入、超限及目标落在另一源行均拒绝。未验生产导入、并行发布、平台授权、Excel 处理或历史迁移。

[ECMAScript 安全整数边界](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-number.max_safe_integer) · [MySQL 整数范围](https://dev.mysql.com/doc/refman/8.0/en/integer-types.html)

<a id="reviewed-copy"></a>

## 预览后有人改价，怎样确保复制成礼品的两件 SKU 都经过确认？

**解决什么业务问题？** 运营按租户和两个 19 位编号选中同条码、不同 SPU 的商品，看到 7500 分和 9200 分。第二件在确认前改成 8900 分。原入口按写入时的值复制，礼品价会变成 8900 分。若业务要求每个价格都经确认，应该拒绝这批旧预览，提示刷新。

**建议怎么使用？** 在[批量复制服务](../../docs/scenarios/catalog-sku-copy-identity.md#reviewed-copy)分成预览和确认两次短事务。预览写在服务端，确认时逐条核对来源与修订。两次请求之间不占数据库连接或行锁。代价是额外的写入、预览留存和确认时的锁等待。仅要求复制最新值时继续用[原事务](verify_copy.py)。若要在源商品变动后仍强制导入历史值，需另定授权和历史快照规则，本例不会这样写。

### 接入位置和依赖

1. **同库建表**　实验先执行 [schema.sql](schema.sql)，再按顺序执行 [preview.sql](preview.sql)。先让所有旧写入端显式指定回执列名，读端区分状态及计划格式。旧的三列无列名 INSERT 无法写入扩列后的表。暂停写入后扩表、回填现有 SKU 修订并安装两个触发器，核对完整后才放行。DDL 步骤不构成一笔可整体回滚的业务事务。
2. **预览接口**　服务端从认证上下文确定租户，操作号为 1 至 40 字节。调用 [preview](preview.py)，用 [plan.mjs](plan.mjs) 检查 1 至 100 个正十进制字符串并精确加 10。事务内先占租户与操作号，按源 ID 数值排序，锁定源行和修订行。保存两端 ID、修订、原 SPU、条码十六进制串和商城价。ID 和修订以字符串传输，价格单位为分。展示字段还应说明目标 SPU 为空、类型为 1、商城价和礼品价都取已核对的源商城价。
3. **确认接口**　服务端重新做授权，调用 [confirm](preview.py)。只接受租户作用域、操作号和原预览号。先锁回执，核对模式和预览号，再逐条锁定并重读。全部匹配才用[共用的 INSERT](verify_copy.py)写目标行，与 COPIED 一起提交。连接需空闲独占，样例使用 PyMySQL 元组游标和 autocommit。预览号用于核对请求，不提供身份认证。
4. **版本来源**　每次 INSERT 或 UPDATE 都在同一事务中推进当前编号的修订。DELETE 后保留上次修订，查无源行就拒绝。同号再插入继续递增。改回原值、无实际变化的 UPDATE 或只改其他字段，都可能要求重新确认。不能清空修订表、绕开触发器或把旧版修订单独恢复到当前目录。

下面是服务层调用片段。单独复用时，当前进程的 Python 导入路径需包含本目录、相邻的 `mysql-commission-settlement` 目录和 PyMySQL 所在目录。默认脚本只用租户 1 至 5。运行此片段的独立副本另给租户 6 准备了 7500、9200 分两个源行，`db` 是已选该库的连接。正常服务在两个请求间结束事务并归还连接。

```python
from preview import preview, confirm

ids = ["2000000000000000001", "2000000000000000257"]
state, doc = preview(db, 6, b"example", ids)
if state == "PENDING":
    print([(x["to"], x["mall_cent"]) for x in doc["items"]])
    # 仅在操作者核对并确认后，另一次请求传回原预览号
    print(confirm(db, 6, b"example", doc["preview_id"]))
```

实跑显示 `[('2000000000000000011', 7500), ('2000000000000000267', 9200)]`，确认返回 `COPIED`。同号预览重试返回原文档，不会把改过的价格刷新进原预览。

### 失败后怎样处理

| 结果 | 后续动作 |
| --- | --- |
| PENDING | 已保存预览，尚未复制。只统计 `state='COPIED'` 的成功批次，不能再统计回执表总行数当成功数。 |
| STALE | 此预览已失效，没有新目标。换新操作号重新展示，再由操作者决定。 |
| CONFLICT / MISSING | 检查作用域、原操作号、预览号、入口和源集合。同号换入口或换源集合不能覆盖旧操作。其他操作号仍能走原入口，强制审批须另行限制旧入口权限。 |
| 目标占用 1062 | 回滚全部目标和关联修订，保留原 PENDING。核对占用归属，不覆盖或擅删。只有确认冲突已解除后才重试。 |
| 锁超时 1205 或死锁 | 显式回滚整笔事务，再用原号有限退避重试。实验实际触发了锁超时，未注入死锁。 |
| COPIED / REPLAY | 已成功。丢回复后换连接按原号重试，先查回执。即使源已删除也不会再写。事务提交结果不明时废弃原连接，不能换号盲试。 |

### 运行、核账与证据

在仓库根执行，使用非 root 用户、Python 3.8+（开启断言）、Node.js、pip、curl。macOS arm64 需 tar 和 shasum，Linux x86_64 需 dpkg-deb 和 sha256sum。[脚本](verify.sh)复用 [Mac](../mysql-commission-settlement/mysql-macos-env.sh) 和 [Linux](../mysql-commission-settlement/mysql-env.sh) 的隔离发行包配置，只在回环地址运行临时 MySQL。

```sh
sh labs/mysql-sku-copy/verify.sh --preview
sh labs/mysql-sku-copy/verify.sh
```

[验证器](verify_preview.py)自动建立合成数据，使用独立连接检查并清理。新模式成功会打印七行 PASS，包括下面两项。

```text
PASS edit first: observed source lock wait, 9200 -> 8900, STALE, targets=0; preview unchanged
PASS confirm first: target, receipt and price waits observed; COPIED + REPLAY; targets=7500/8900, source=9700
```

若要人工核对，可在其 `exercise` 结束前对实验库执行以下查询。

```sql
SELECT state, COUNT(*) AS batches FROM copy_receipt
WHERE tenant_id=1 GROUP BY state ORDER BY state;

SELECT CAST(sku_id AS CHAR) AS sku_text, mall_cent, gift_cent, offer_type
FROM sku WHERE tenant_id=1
  AND sku_id IN (2000000000000000011,2000000000000000257,2000000000000000267)
ORDER BY sku_id;
```

第一条应返回 COPIED 和 STALE 各一批。第二条按编号排序的末三位依次为 011、257、267。两件礼品的两列价格分别为 7500/7500 和 8900/8900，中间源商品的商城价已是 9700。核账 SQL 已在独立副本执行。

2026-12-18，macOS 26.5 arm64、Node.js 22.16.0、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TCP/TLS。原模式与预览模式均实跑，包含一次重新下载校验发行包后运行预览模式。

| 操作 | 观察结果 |
| --- | --- |
| 改价先持锁，确认等待 | 9200 变成 8900，确认返回 STALE，目标 0 件。原模式另验改价已提交后使用 8900。 |
| 改回原价、同号同值重建、换条码、删除 | 四批都失效。缺源时首次预览也不遗留回执。 |
| 第二件已占用 | 第一件和它的修订一并回滚，原有目标未覆盖，批次仍为 PENDING。 |
| 确认先锁源，第二个目标被未提交写入挡住，另一人重复确认并有人改价 | 观察到目标、回执及源价三处等待。阻挡者回滚后，一次 COPIED、一次 REPLAY。两件目标按预览落库，随后源价改为 9700。 |
| 第二个目标持续被锁 | 1205 后无目标，释放锁再按原预览成功。另一个租户同号的 STALE 不变。 |
| 真实提交后在应用中注入中断，再删除源行 | 新连接返回 REPLAY，原两件目标和预览号均不变。 |

测试通过 `data_lock_waits` 的双方事务 ID 关联 `INNODB_TRX` 与连接，核对表名和阻塞关系。重复键等待时仅看线程列曾把插入方认成等待者。轮询间隔为 160 毫秒，避开本版 [事务信息缓存的 100 毫秒刷新限制](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/trx/trx0i_s.cc)。以观测到的等待关系和最终状态为准。

独立副本分别忽略修订号、移除插入触发器、忽略预览号、跳过确认复核、改为覆盖写入、重试时先验当前源行，六种改动均使测试失败。

未验证真实授权和审批、生产在线迁移、跨库写、回执到期、主从切换、历史回档、网络层提交回包丢失或 Linux 上的新路径。本例只处理固定加 10 规则，不处理同条码自动归并。

官方参考见 [触发器](https://dev.mysql.com/doc/refman/8.0/en/trigger-syntax.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[锁等待表](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)、[事务与连接](https://dev.mysql.com/doc/refman/8.0/en/information-schema-innodb-trx-table.html)、[事务错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)和 [Node.js 22.16.0 大整数示例](https://github.com/nodejs/node/blob/v22.16.0/test/parallel/test-buffer-bigint64.js)。
