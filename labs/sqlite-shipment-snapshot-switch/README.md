# SQLite 发货快照切版后，让每次导出读同一版

**解决什么问题？** 仓库用同一个下载入口读 SQLite 快照。第 7 版有 000021、000042；第 8 版是 000021、000088。两版都是两票、运费 200 分。发布后若拿新版本号配池里的旧连接，导出会把旧运单标成第 8 版，光看张数和金额发现不了。

**怎么使用？** 每个发货快照使用新的不可变 SQLite 文件。发布端先关掉写连接、独立重开核验，再在同一目录用 `os.replace` 只替换小的 `current` 文本指针。导出服务每个请求只查一次指针，用对应文件的只读连接读完所有行。已有请求读完旧版，新请求重新解析指针，不跨版本复用连接。不要重命名或覆盖仍在用的 SQLite 数据库文件。

1. 单发布者在受信的同一文件系统建立未使用的 `report-8.sqlite`，把版号和业务行写在同一库。这个示例为构建完成的离线快照并使用 DELETE journal；源库仍在写、特别是 WAL 库时，用 [Online Backup](../sqlite-online-shipment-backup/README.md#pinned-handoff) 或其他一致快照，再准备候选文件。不要直接复制活跃主库文件。
2. [发布入口](verify.py)用 `mode=ro` 重开候选，校验库内版本、`PRAGMA quick_check` 和可信交接清单的精确运单及金额。本例用独立预期行测试；真实清单由批准源单独提供。验证成功才替换指针，不把候选发现或测试通过本身当成已发布。旧版候选或内容不符时保留原指针。
3. 下载端按该次打开的文件版本来报告版本，完整请求都用该连接。若设置连接池，可按版本分池，并在所有旧读者离开前保留旧文件。本例不实现分池或清理。文件缺失或版号不一致时拒绝服务当前版，别读旧库却回新版本号。

需 CPython 3.12（含 SQLite，无第三方库）。仓库根：

```sh
python3 -B labs/sqlite-shipment-snapshot-switch/verify.py
```

2026-12-24，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0。实际单机文件、两条独立读连接：指针从 7 切 8，已经打开的读请求仍得到 7/000021+000042；新请求得到 8/000021+000088。两版均 200 分。版号 9 但错运单的候选和倒退到 7 的尝试均拒绝，8 继续有效。只验证单发布者、真实 SQLite 读和同文件系统指针替换，不含 HTTP、跨机共享目录、电源故障、持久化 fsync 协议或历史文件回收。

参考 [SQLite 关于改名/删除正在使用的数据库](https://www.sqlite.org/howtocorrupt.html#_unlinking_or_renaming_a_database_file_while_in_use)、[SQLite 只读 URI](https://www.sqlite.org/uri.html)与 [SQLite 官方 URI 测试](https://github.com/sqlite/sqlite/blob/master/test/uri.test)、[Python os.replace](https://docs.python.org/3.12/library/os.html#os.replace)。
