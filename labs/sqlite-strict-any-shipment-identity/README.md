# SQLite STRICT ANY：把运单号当文本，不让 000042 和 42 合并

**解决什么问题：** 第三方运单号是数字样式的字符串，`000042` 与 `42` 是两个不同包裹。SQLite 普通表的 `ANY` 列仍可能把数字样式文本转换为整数；用它做唯一键，第二个包裹可能被当重复忽略。

**怎么使用：** 如果业务只接受文本编号，接收边界先拒绝非字符串，再用绑定参数写 `TEXT PRIMARY KEY`。不要指望 `STRICT TEXT` 自己拒绝所有整数输入，它仍可做无损的类型转换。只有确实要保留混合存储类型时才选 `STRICT ANY`；其中数字 42 和文本 `"42"` 又是不同的键，需要明确定义业务身份。

```sh
python3 -B labs/sqlite-strict-any-shipment-identity/verify.py
```

需要 Python 3 的标准 `sqlite3` 模块，链接到 SQLite 3.37+。示例真实运行内存 SQLite：普通 ANY 把 `000042` 存成整数 42，忽略另一个文本 ID；STRICT ANY 保存两份独立文本，还能插入整数 42；STRICT TEXT 会把传入整数 7 存为文本，应用边界校验才拒绝非文本参数，保留前导零及 19 位 ID。只验证合成数据和 SQLite 语义，不接实际导入器，也不外推到 MySQL。

[SQLite 严格表中的 ANY](https://www.sqlite.org/stricttables.html#the_any_datatype) · [SQLite 类型亲和性](https://sqlite.org/datatype3.html#type_affinity) · [上游严格表测试](https://sqlite.org/src/file/test/strict1.test)
