# etcd Watch 历史压缩后的恢复

## 在项目中解决什么问题

派单服务把 `/mcl/dispatch/workers/` 下的 Worker 与接单容量保存在本地。服务离线太久，原来记录的修订号被 etcd 压缩后，从旧位置恢复 Watch 会被服务端取消。此时重新读取当前前缀快照，整体替换本地列表，再继续接收更新。离线期间已删除的 Worker 也会随快照更新从本地移除。

etcd 存储当前配置和可保留的变更历史。Go Client 使用 `Get` 和 `Watch` 同步派单服务的本地状态。仓库中的[租约选主实验](../etcd-leader-election/README.md)演示由哪个副本执行任务，本实验演示每个副本如何恢复自己的状态。

## 怎么使用

1. 通过 `Get(ctx, prefix, clientv3.WithPrefix())` 获取当前列表。使用默认的线性一致读，记录 `Header.Revision` 作为这份完整快照的版本。
2. 从本地已应用的修订号加一重新订阅。`Watch` 的起始修订号包含在监听范围内。本例断开消费者期间更新 `worker-a`、删除 `worker-b`、新增 `worker-c`，再由实验发布端执行压缩。
3. 当 Watch 返回 `Canceled=true` 且 `CompactRevision>0` 时，重新读取当前前缀并**整体替换**本地快照。只合并读到的键会留下已经删除的 Worker。
4. 从新快照的 `Header.Revision + 1` 创建 Watch，通过 `PUT` 更新值、通过 `DELETE` 移除键。实验在读取快照和创建 Watch 之间故意写入一次，验证这段窗口内的变更也能收到。[Watch API 字段](https://etcd.io/docs/v3.6/dev-guide/api_reference_v3/#message-watchresponse-apietcdserverpbrpcproto) · [Range 与 Watch 的一致性](https://etcd.io/docs/v3.6/learning/api_guarantees/)

应用应保存自己实际应用的修订号。实验从事件的 `Kv.ModRevision` 取得该值。持久化缓存时，更新本地状态与推进修订号需要一致；用于重建的是当前状态，已经被压缩的中间事件无法从 etcd 回放。[历史 Watch 与压缩](https://etcd.io/docs/v3.6/dev-guide/interacting_v3/#compacted-revisions)

## 怎么运行和验证

需要 Go 1.24+、curl 和 etcd 官方 3.6.8 二进制。从发行页按系统及架构下载安装包，将 `etcd` 加入 `PATH`，或用 `ETCD_BIN` 指向已解压的可执行文件。[etcd 3.6.8 官方发行页](https://github.com/etcd-io/etcd/releases/tag/v3.6.8) · [安装说明](https://etcd.io/docs/v3.6/install/)

从仓库根目录执行以下命令。

```sh
sh labs/etcd-watch-compaction/verify.sh
```

脚本创建单节点实例，只监听 `127.0.0.1`。客户端和对等节点端口默认分别是 `32379` 与 `32380`，可用 `ETCD_LAB_CLIENT_PORT` 和 `ETCD_LAB_PEER_PORT` 修改。脚本退出时停止实验进程并删除临时数据。Go 程序先核对这个单节点的实验名称，再写入和压缩数据。

| 阶段 | 实测结果 |
| --- | --- |
| 初始读取 | 修订号 `2`，本地包含 `worker-a` 与 `worker-b`。 |
| 从旧位置重连 | 从修订号 `3` 监听被取消，返回 `CompactRevision=4` 和 `ErrCompacted`。 |
| 重读并替换快照 | 修订号 `4`，只含 `worker-a=capacity=3` 和 `worker-c=capacity=1`，已删除的 `worker-b` 消失。 |
| 从新快照加一恢复 | 从 `5` 监听，收到创建 Watch 前写入的 `worker-c=capacity=2`。 |
| 继续接收更新 | 修订号 `6`，收到同一事务的删除和新增，本地最终只含 `worker-c=capacity=2` 和 `worker-d=capacity=4`。 |

2026-12-03 在 macOS 26.5 ARM64、Go 1.24.2 下，使用官方 etcd 3.6.8 与同版本 [Go Client](https://github.com/etcd-io/etcd/blob/v3.6.8/client/v3/watch.go) 完成以上验证。
