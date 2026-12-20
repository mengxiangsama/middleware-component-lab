# SQLite 离线运单复查：先定一批，再更新复查顺序

**解决什么问题：** 发货台按「上次安排时间」挑还没结案的运单，本轮安排后要把它移到队尾。如果一边遍历 SQLite 游标一边更新索引里的时间，本轮可能重复选中刚处理的票，占用这批名额。这里讨论生成本地复查计划，不是再次向承运商开单。

**怎么用：** 每个调度批次有稳定批次号。短写事务内先读并关闭有上限的候选游标，再更新所选运单的安排时间，同时写批次及其运单列表。失败整批回滚。同号重试直接读已提交列表，不把随后进来的运单塞回旧批次。

## 最小接入

依赖 Python 3 自带的 SQLite，无外部服务。[代码与 DDL](verify.py)用 `(open, last_planned, id)` 索引固定排序，每批绑定正整数上限（示例 ≤ 1000），先 `BEGIN IMMEDIATE` 再选。只在内存保留本批 ID，关闭游标后才改排序字段。用 `(batch, parcel_id)` 唯一键保持一批一票，批次头保留空批次；相同批次号只能代表同一次计划，不用来换条件强制重扫。

如果实际要向承运商查单，提交后再由另一个阶段按批次／运单处理结果并记录去重，不把网络请求放进 SQLite 写事务。本例没有做投递、租约或严格一次的外部副作用。大批量改为多个有界批次；若需要对整份固定清单分块，先持久化清单再分页，不能靠不断变化的排名当游标。

```bash
python3 -B labs/sqlite-carrier-plan-scan/verify.py
PYTHONOPTIMIZE=1 python3 -B labs/sqlite-carrier-plan-scan/verify.py
```

## 核对

本次执行计划边读边改实际得到 7、8、7；这种表现和索引、版本有关，不假定一定重复。正确路径按固定列表得到 7、8，已关闭的 9 不动；中途失败后没有批次和优先级更改。关闭并重新连接后，旧批次还是 7、8；新来的 6 只有下一批安排。云端小型文件库实测，不含并发调度、外部 HTTP、断电或真实承运商。

参考：[SQLite 同连接遍历时修改的隔离说明](https://sqlite.org/isolation.html) · [SQLite 事务](https://sqlite.org/lang_transaction.html) · [SQLite 官方 UPDATE 测试](https://github.com/sqlite/sqlite/blob/master/test/update.test)。
