# SQLite 运费费率：一个包裹必须匹配一条费率

**解决什么问题：** 仓库离线对账按承运账户和服务档位取整分费率。费率 CSV 多一行时，SQLite 的标量子查询直接取第一行；缺行时返回 NULL，外层一旦转成 0 就和真实免运费混在一起。封账前要能指出哪票缺价、哪票有多个价格。

**怎么用：** 将当前账期、币种和来源版本的费率先入暂存表。逐票按承运账户和服务档位左连接，数右表非空主键。匹配数不是 1 时整批拒绝并保留旧报表；没有异常时，才在同一写事务替换报表。

## 最小接入

依赖 Python 3 自带的 SQLite 驱动（脚本使用 SQLite 3.37+ 的 STRICT 表），无需服务或配置文件。将源快照先写入暂存，运单号按字符串绑定，`cents` 使用非空整数。查询的关键部分：

```sql
SELECT s.tracking, COUNT(r.line_id) AS matches,
       CASE WHEN COUNT(r.line_id) = 1 THEN MIN(r.cents) END AS cents
FROM shipment AS s
LEFT JOIN staged_rate AS r
  ON r.account = s.account AND r.service = s.service
GROUP BY s.tracking;
```

不要用 `COUNT(*)`，它会数到左连接为未匹配运单生成的空行。这里的 `MIN` 只在已证实恰好一条时取值，不是多价择低。同金额重复输入仍算待核查。若来源允许同键多条明细，先定义该账期的有效行或聚合规则，再做唯一性核对。

SQLite 负责读同一份本地输入和原子换版；发布器先检查匹配数，再删除旧明细并写新明细，失败回滚。调用方必须在事务外调用本例的发布方法，验收的是提交后的 `published`，不是 SQL 成功或待发布小计。

```bash
python3 -B labs/sqlite-freight-rate-cardinality/verify.py
PYTHONOPTIMIZE=1 python3 -B labs/sqlite-freight-rate-cardinality/verify.py
```

## 业务核对

旧查询把 0007 的两条费率选成 600 分，把缺价的 0009 当 0 分。正确路径同时指出两条及零条，旧报表 1200/0/300 分不变。修正来源后模拟第三票写失败，旧报表仍完整；再重跑得到 900/0/400 分，真实自提零价仍为 0，重跑不增加行。

实测环境：OpenAI 云端 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0，用内存数据库验证查询与发布事务。没有连接真实承运商、处理并发上传、检查输入文件或实现费率生效时间筛选。只适合已固定账期、币种、费率文件版本的本地对账。

参考：[SQLite 标量子查询](https://sqlite.org/lang_expr.html#subquery_expressions)、[COUNT 规则](https://sqlite.org/lang_aggfunc.html)、[官方子查询测试](https://github.com/sqlite/sqlite/blob/master/test/subquery.test)。
