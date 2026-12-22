# SQLite STRICT ANY：把运单号当文本，不让 000042 和 42 合并

**解决什么问题：** 第三方运单号是数字样式的字符串，`000042` 与 `42` 是两个不同包裹。SQLite 普通表的 `ANY` 列仍可能把数字样式文本转换为整数；用它做唯一键，第二个包裹可能被当重复忽略。

**怎么使用：** 如果业务只接受文本编号，接收边界先拒绝非字符串，再用绑定参数写 `TEXT PRIMARY KEY`。不要指望 `STRICT TEXT` 自己拒绝所有整数输入，它仍可做无损的类型转换。只有确实要保留混合存储类型时才选 `STRICT ANY`；其中数字 42 和文本 `"42"` 又是不同的键，需要明确定义业务身份。

```sh
python3 -B labs/sqlite-strict-any-shipment-identity/verify.py
```

需要 Python 3 的标准 `sqlite3` 模块，链接到 SQLite 3.37+。示例真实运行内存 SQLite：普通 ANY 把 `000042` 存成整数 42，忽略另一个文本 ID；STRICT ANY 保存两份独立文本，还能插入整数 42；STRICT TEXT 会把传入整数 7 存为文本，应用边界校验才拒绝非文本参数，保留前导零及 19 位 ID。只验证合成数据和 SQLite 语义，不接实际导入器，也不外推到 MySQL。

[SQLite 严格表中的 ANY](https://www.sqlite.org/stricttables.html#the_any_datatype) · [SQLite 类型亲和性](https://sqlite.org/datatype3.html#type_affinity) · [上游严格表测试](https://sqlite.org/src/file/test/strict1.test)

<a id="recover-text-id"></a>

## 旧库已经把两个运单号都写成 42，怎么恢复？

**解决什么问题？** 普通 SQLite 表已经把 `000042` 和 `42` 都保存为整数 42。改成 TEXT 或按固定宽度补零无法恢复原号。若旧表仍保留独立来源行号，包裹依然按该行号关联，可以凭独立原件把两个身份拆开，保住各自费用和包裹。

**怎么使用？** 上游从已核定的原始回执生成一张本账户清单：稳定来源行号、原文运单号、已核对费用分。现有 SQLite 账只提供旧行和包裹引用，不充当原文来源。[发布入口](recover.py) 先核对清单唯一、来源全覆盖、旧整数/文本与原件对应、逐行金额一致；SQLite 用 `BEGIN IMMEDIATE` 隔离同库写者，按来源行迁移包裹到已恢复的文本 ID，检查外键及逐包裹结果后才提交。应用启用 `PRAGMA foreign_keys=ON`，报告读新明细，后续入口只接受文本编号。失败先完整回滚，再按同一份批准原件重试，不在原库猜号补账。

```sh
# Python 3 标准库 sqlite3，SQLite 3.37+，在仓库根目录
python3 -B labs/sqlite-strict-any-shipment-identity/test_recover.py
```

2026-12-22 云端 Linux x86_64、Python 3.12.16、SQLite 3.55.0，实际 WAL 文件两连接。旧两行同为整数 42，成功时恢复 `000042` 和 `42`，3 个包裹分别挂回原行，费用 1200+900 分。清单缺行、重复号、金额对调、写锁阻塞以及提交前注入失败均保留旧报 1400 分；旧 WAL 读者继续读完整旧报，重开后读完整 2100 分。原件重跑结果不变。

仅限小批、单承运账户、原件确实可信且保留稳定行 ID。若旧唯一键已吞掉某行、没有包裹归属键、旧金额也不可信，或原件把两个同值整数的身份误配，当前库不能证明正确；必须拿原业务回执重新建账。本例未验真实原件、历史库在线切换、跨文件原子性或大批容量。[SQLite 类型亲和性](https://sqlite.org/datatype3.html#type_affinity) · [STRICT 表](https://sqlite.org/stricttables.html) · [SQLite 官方源镜像](https://github.com/sqlite/sqlite)。
