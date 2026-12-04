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

从仓库根目录自动复验，需 Python 3 与 zstd CLI（实测 1.5.7）：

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
