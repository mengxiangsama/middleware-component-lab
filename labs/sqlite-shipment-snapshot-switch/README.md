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

<a id="retirement-before-open"></a>

## 还没打开文件的旧请求，怎样避免被回收任务漏算？

**解决什么问题？** 只按已经打开的连接计数有空档：请求先选第 7 版，尚未打开 SQLite 文件，第 8 版已发布，此时清理器看不见该请求。第 7 版删掉以后，请求打开就失败。不能拿第 8 版顶替第 7 版的历史下载。

**怎么使用？** 单机 Linux、所有发布/下载/回收都经过同一个协议时，用一个短期全局文件锁加每版一把持有至读完的文件锁。使用 Python 3.12 自带的 `fcntl.flock`、`sqlite3`，无额外依赖。

1. 当前下载在全局**共享**锁内解析指针、确认候选文件存在，并取得该版**共享**锁，然后释放全局锁。关闭 SQLite 连接、完成该版所需的文件读取后才释放版本锁；若 HTTP 流直接读取该库，须覆盖整个读取过程。
2. 发布只在全局**排他**锁内切换指针，不需要等待旧版读完。清理器用同一全局排他锁保护当前指针，只对**已满足保留规则**的旧版尝试非阻塞版本排他锁；抢不到跳过，抢到才删除对应快照。锁文件不随数据库删除，否则不同进程可能锁到同名不同文件。
3. 显式取旧版时，由服务端根据已发布任务的持久回执确定版本，并按同样方式持锁。不接受客户端任意指定一个尚未发布的文件。原件不可读时明确报告不可用，不静默换版。文件锁只保护在途读取，不能代替回执或面向客户的保留期限。

```sh
python3 -B labs/sqlite-shipment-snapshot-switch/verify_retirement.py
```

2026-12-24，托管 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0。[真实文件锁、暂停点与双连接断言](verify_retirement.py)中，不持锁的读者选中 7 后暂停，切 8、清理后 SQLite 报 `SQLITE_CANTOPEN`。持锁版本允许切换，清理遇到读者跳过。暂停者后来仍得到 7/000021+000042，新请求得到 8/000021+000088，均 200 分。旧读者释放后删除 7，指定 7 明确不可用。只测同进程多线程，但用独立描述符和真实 Linux flock；未测跨进程部署、NFS、多主机、HTTP、保留决策或掉电。

参考 [Python flock](https://docs.python.org/3.12/library/fcntl.html#fcntl.flock)、[Linux flock(2)](https://man7.org/linux/man-pages/man2/flock.2.html)、[Linux 锁实现](https://github.com/torvalds/linux/blob/master/fs/locks.c)及 [SQLite 不要重命名或删除在用库](https://www.sqlite.org/howtocorrupt.html#_unlinking_or_renaming_a_database_file_while_in_use)。
