# etcd Watch：同一次路由切换要整体应用，再推进修订号

## 这个组件在项目中解决什么问题

东仓故障时，调度配置用一个 etcd 事务关闭东仓、开启西仓。缓存消费者收到两条同修订号的事件，如果只落第一条便把断点推进，重连时会跳过第二条，缓存可能两个仓都不接单。目标不是记住「最后看到的事件」，而是记住「最后完整落地的修订」。

## 怎么使用

1. 对路由前缀做一次线性一致 `Range`，按返回内容建立快照，保存响应头的修订号 R。从 R+1 开始 Watch，订阅同一前缀。业务方用一个 Txn 同时改相关键。
2. 妥善处理 Watch 客户端的响应边界：普通未分片的 Watch 不会拆开同一修订号，但一个响应可以含多个修订。对照事件的 `kv.mod_revision`，按顺序处理一个完整修订，不能只取响应头或第一个事件作已处理断点。若显式开启 watch 分片，先让客户端完整重组后再应用；不能假定一个网络分块就是一个修订。
3. 把一组路由更新和本地断点放入同一事务。未完成就一起回滚，复连从上次已提交修订 +1 开始。这里 etcd 是配置源，SQLite 仅保存待切换的本地缓存和断点；外部接单动作仍需另做幂等。超出历史保留时用 [已压缩 Watch 重建](../etcd-watch-compaction/README.md) 重新读取当前全集。

```sh
# Python 3.12 + 官方 etcd 3.6.8；脚本自己启动隔离的回环单节点。
ETCD_BIN=/path/to/etcd python3 -B labs/etcd-route-watch-revision-group/verify.py
```

Debian 13 x86_64 / etcd 3.6.8 / CPython 3.12.16 / SQLite 3.53.1：[实验](verify.py) 实际得到响应事件修订 `4, 4, 5`，前两条分别关闭东仓、开启西仓。错误地从 5 重连只返回后续标记，不能补回西仓。半组本地写入回滚后新连接仍见东开西关、断点 3；完整重放后见东关西开、断点 4。末尾仅核对远端状态，不把后续标记计入已应用状态。没有验证多节点故障转移、显式分片、生产鉴权或真实流量。临时进程、数据和本地库自动清理。

[etcd 3.6 API guarantees：Watch](https://etcd.io/docs/v3.6/learning/api_guarantees/) · [Txn / Watch API](https://etcd.io/docs/v3.6/learning/api/) · [官方 3.6.8](https://github.com/etcd-io/etcd/releases/tag/v3.6.8)
