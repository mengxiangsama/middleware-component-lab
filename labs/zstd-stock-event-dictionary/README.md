# Zstandard 字典：压缩每条独立传输的库存事件

## 这个组件在项目中解决什么问题

库存数量变化会即时推给多个仓库系统，不适合等一批事件凑成大文件。单条 JSON 不到 300 字节，其中重复出现的字段和枚举占很大比例，普通压缩看不到其他事件里的重复字符串。Zstandard 可从同类型历史样本训练一份共享字典，缩小每条独立的消息，但消费者必须拿到对应字典才可解压。

## 怎么使用

1. 从与待发送事件格式相近的历史数据中取样，用官方 `zstd` 训练。训练数据应与测试样本分离，不用有敏感原文的数据训练要向其他方分发的字典。
2. 先把新版字典登记、交付给消费者，再切换生产者。发件端传字典版本与压缩帧，接收方用同一版本解压后再交给业务解析。消费者遇到缺失或不匹配的字典应重试拉取或隔离消息，不能把失败当作空记录。历史消息可重放多久，所需旧字典就至少保留多久。
3. `dictID` 只用于识别字典，不保证真实性或防碰撞。真实分发还要以可信来源核对字典的摘要与格式；不要只看帧大小，把字典自身的成本也算进去。

最小 CLI 对照（假定已有独立历史样本和库存事件）：

```sh
zstd --train --maxdict=4096 --dictID=49011 -o stock-v1.dict history/*.json
zstd -3 -D stock-v1.dict -o event.json.zst event.json
zstd -d -D stock-v1.dict -c event.json.zst > decoded.json
cmp event.json decoded.json
```

从仓库根目录自动复验，需 Python 3.11+、SQLite 3.37+ 与 zstd CLI（实测 1.5.7）：

```sh
python3 -B labs/zstd-stock-event-dictionary/verify.py
```

| 48 条独立的留出样本 | 实测合计 |
| --- | ---: |
| 未压缩 | 14,000 字节 |
| 无字典，分别压缩 | 11,153 字节 |
| 有字典，分别压缩 | 1,931 字节 |
| 含一次性分发的 4,096 字节字典 | 6,027 字节 |

两种方案都逐条解压并核对原始字节；无字典或给错版本都失败，新旧帧分别用对应版本可读。Debian 13 x86_64、CPython 3.12.16；数据是合成样本，不代表生产压缩率或吞吐。本例不连接消息中间件；现有的 [流式压缩 CSV](../zstd-warehouse-csv-export/README.md)整份归档使用无字典方案，两种模式适用场景不同。

参考：[Zstandard 官方小数据示例](https://github.com/facebook/zstd#the-case-for-small-data-compression) · [官方命令行文档](https://github.com/facebook/zstd/blob/v1.5.7/programs/zstd.1.md) · [官方字典压缩示例](https://github.com/facebook/zstd/blob/v1.5.7/examples/dictionary_compression.c)

<a id="dictionary-replay"></a>
## 找回旧字典后，补放消息会让下架商品恢复可售吗？

[库存看板](../../docs/scenarios/stock-display-out-of-order.md#dictionary-replay)按仓库和 SKU 持久保存上架标记、数量和业务版本。适用于可信、大小受控、每条消息一个完整 JSON 快照的小型本地读库。只为降低传输量才需要字典，普通未压缩事件仍要检查业务版本。

1. 用 [DDL 和 apply_frame](replay.py) 建表并接到消费入口。先从权威源初始化，缺行返回 NEED_BASELINE，不能从任意迟到消息建档。下架后也保留该行。
2. 传空闲的默认 sqlite3 连接、可信标签到字典文件的映射、消息字典标签和帧。使用示例格式第 4 版，增加 listed 和 stockRevision。字典标签只决定如何解码。缺字典或解码失败时保留原消息，核对版本并补齐字典后重试。解析异常也不得当成零库存。
3. BEGIN IMMEDIATE 后对同仓同 SKU 比较 stockRevision。旧版忽略，同版同值重复，同版异值停止并核查权威记录。更新同时写状态和数量。写锁忙时有界退避再试，提交后才确认消息。缺帧时要另做回源核对，不能用展示值扣库存。

从仓库根运行 `python3 -B labs/zstd-stock-event-dictionary/verify.py`。2026-12-26，macOS 26.5 arm64、Python 3.13.7、zstd 1.5.7 和 SQLite 3.50.4。两次运行 [轮换测试](verify.py) 均通过，同时回归 48 条留出样本。

```text
reopen: v1/41 stale, v2/42 off, conflict blocked, busy retry v1/43 listed=1 qty=2, X unchanged
```

W 仓原为第 40 版 4 件。缺字典、错字典均未改写。第 42 版下架后重开文件，补放第 41 版的 5 件仍为下架、数量 0，同版异值也被拒绝。另一连接遇到 SQLITE_BUSY，释放锁后用旧字典重试第 43 版，才恢复上架 2 件。X 仓同 SKU 仍为 8 件。未验真实分发、消息确认、持续补扫和跨机恢复。

[命令说明](https://raw.githubusercontent.com/facebook/zstd/v1.5.7/programs/zstd.1.md) · [字典解压示例](https://raw.githubusercontent.com/facebook/zstd/v1.5.7/examples/dictionary_decompression.c) · [SQLite 写事务](https://www.sqlite.org/lang_transaction.html)
