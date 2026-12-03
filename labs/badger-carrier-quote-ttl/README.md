# Badger + Go：本地保存承运商报价及有效期

仓库边缘服务会缓存承运商给出的短期运费报价。进程重启后，可用的报价仍能从本机读取，但读取或重新打开数据库时，报价的有效期应继续沿用原始期限。用 Badger 按条目设置 TTL，可以让短期报价按承运方案分别到期，同时保存仓库基础配置。

## 接入项目

1. 给仓库服务指定专用 Badger 数据目录。进程启动时打开这个目录，正常退出时关闭数据库。示例为报价键使用 `carrier-quote:` 前缀。
2. 收到报价后，调用 [`StoreQuote`](quotes.go) 将金额分和报价 TTL 写入。它用 `NewEntry(...).WithTTL(...)` 设置条目的绝对到期时间，单位为秒。
3. 用 [`LookupQuote`](quotes.go) 在只读事务中查询价格和 `ExpiresAt()`。读到 `badger.ErrKeyNotFound` 时走重新询价流程。过期条目可由 Badger 后续回收。
4. 仓库币种等长期配置用普通 `Set` 写入。示例把它与短期报价存在同一个 Badger 数据库中。

## 本地验证

实测使用 Go 1.24.2、Badger v4.9.6。测试使用真实临时存储、关闭后重新打开，并等待 Badger 记录的到期时间。完成后会删除临时数据。

```bash
go -C labs/badger-carrier-quote-ttl test -count=1 -v
```

| 检查 | 实测结果 |
| --- | --- |
| 标准方案 1,299 分，TTL 4 秒 | 重新打开数据库后仍能读取，到期时间保持不变 |
| 标准方案到期 | 返回 `badger.ErrKeyNotFound` |
| 快递方案 2,499 分，TTL 1 分钟，仓库币种 CNY | 标准方案到期后仍能读出两条数据 |

## 官方参考

- [Badger v4.9.6 发布记录](https://github.com/dgraph-io/badger/releases/tag/v4.9.6)
- [Badger WithTTL](https://pkg.go.dev/github.com/dgraph-io/badger/v4#Entry.WithTTL)
- [Badger ExpiresAt](https://pkg.go.dev/github.com/dgraph-io/badger/v4#Item.ExpiresAt)
