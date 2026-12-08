# SQLite 增量 BLOB：按块接收文件，整份验过再更新发货缓存

## 这个组件在项目中解决什么问题

边缘仓缓存最后一份可用发货清单。上游分块传新版文件，预计 24 字节却少了一段时，不能把文件尾的预分配零填充当真实数据；长度正确也不能代替摘要校验。需要避免整份文件都进内存，同时确保外部读取者只看到上次已验证的文件或完整新版。

## 怎么使用

1. 用 Python 3.12 自带 sqlite3。缓存表保留 rowid，在事务开始后用 `zeroblob(size)` 预分配已知长度，通过同一连接的 `blobopen` 按块写。先验证可信清单的长度上限；示例上限 64 KiB，不照搬生产限制。普通 blob handle 不能扩长，不使用 WITHOUT ROWID 表。
2. 每写一块累计长度和 SHA-256。先关闭 handle，再检查精确长度和可信清单摘要，成功才提交版本和内容；写入失败、截短或比对失败均回滚。在生产中配好源方认证、写锁预算和失败重试；不要把单纯摘要相同当成来源可信。长网络传输可先落临时文件，减少持有写事务的时间。
3. 读者从新连接同时查版本和 BLOB。不要把预分配成功当成导入成功。

```sh
python3 -B labs/sqlite-shipment-blob-staging/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.53.1 实测：截短、越界、多字节内容不匹配三种情况，独立读取仍见完全相同的版本 7 和旧字节；正确分块后才得到版本 8，逐字节核对带 NUL 的内容并核对摘要。仅验证临时库事务与分块写，未测试并发写入、网络或断电耐久。退出后删除临时数据库。

[Python Blob](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Blob) · [SQLite 增量 BLOB 打开](https://www.sqlite.org/c3ref/blob_open.html) · [CPython SQLite 测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_sqlite3/test_dbapi.py)
