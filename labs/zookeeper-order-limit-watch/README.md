# ZooKeeper 一次性 Watch：把通知当作刷新信号，不当作变更流水

## 解决什么问题，怎么使用

门店接单上限开始是 5。运营先改成 8，随后在应用重新监听前又改成 12 和 0。Worker 不应把第一条通知当成一条完整的业务命令，也不能假定每个值都有通知。用 ZooKeeper 原生客户端的 `getData(path, watcher, stat)` 同时读取当前配置和注册下一次监听；消费通知后再读最新值和版本。

需要 JDK 21、curl、SHA-512 工具和 Apache 下载站网络。从仓库根目录运行：

```sh
sh labs/zookeeper-order-limit-watch/verify.sh
```

脚本下载并比对 ZooKeeper 3.9.7 官方 SHA-512；用真实 ZooKeeper 单节点服务器及两个本机回环会话，不依赖 Docker。

## 在哪里接入

1. Java 使用 `org.apache.zookeeper:zookeeper:3.9.7`。管理端维护专用 znode、配置值和数据版本；样例用 `setData(path, value, expectedVersion)` 依序写入。生产应配置鉴权和 ACL，本例开放 ACL 只用于隔离的回环夹具。
2. 订阅端用一次 `getData(path, watcher, stat)` 覆盖当前读取和安装 Watch，不先做无 Watch 的读取再分一次另行订阅。校验配置后以完整快照更新 Worker。回调只发刷新信号，耗时逻辑交给业务线程。
3. 标准 Watch 是一次性的。收到通知后重新执行有 Watch 的读取。间隔中可能漏掉逐次变化；本例版本从 1 到 3，但当前可直接恢复到 0，按业务暂停接单。恢复后再次收到新通知并读版本 4。需要逐条审计时另存持久化变更记录，不从 Watch 推导历史。
4. 删除、断连和会话过期需要单独定义安全状态与重建过程。不要把本机保存的旧上限当成始终实时。

## 如何核对

| 测试阶段 | 读值、版本及事件 |
| --- | --- |
| 首次带 Watch 读取，随后改成 8 | 起初 5 / v0；第一次 Watch 收到该节点变更 |
| 故意不重新注册，连续改成 12、0 | 旧 Watch 不再收到通知；重新读取并注册时看到 0 / v3 |
| 再次修改为 4 | 新 Watch 收到通知；读取 4 / v4 |

只验证已连接、单节点、顺序写入下的 Watch 语义，不执行真实接单、不覆盖连接故障、认证、集群切换或审计。

[ZooKeeper 3.9.7 Watch 文档](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html#ch_zkWatches) · [官方版本与下载](https://zookeeper.apache.org/releases/) · [ZooKeeper 3.9.7 源码](https://github.com/apache/zookeeper/tree/release-3.9.7)

<a id="recreated-limit"></a>

## 配置删除后同名重建，不能沿用旧上限

**解决什么？** 一个门店原本允许一次接 4 单。删配置时应该暂停，重建后只允许接 1 单；新节点的 `version=0` 不是迟到的旧值。

**怎么用？** 让唯一的刷新循环掌握门店的当前快照，业务线程每次判定只读一份。安装 Watch 时顺便读数据。不存在时转为暂停，调用 `exists(path, watcher)` 安装创建 Watch；若此时已经存在，立即重读正文，不能再等一次创建通知。多次删建就有界重读，无法确认时暂停并靠补扫恢复。非法值不沿用旧值，但是保持数据 Watch，修正后可以恢复。示例只接受 0 到 999，合法 0 表示主动停接；生产应将合法 0 和异常暂停分别记指标。

同一服务数据历史中，以 `Stat.czxid` 区分创建身份，`Stat.version` 仅是当前节点内的修改次数；也不要把 `czxid` 直接当成跨集群、从备份回档或下游写入的防护凭据。Watcher 收到删除后即便下一次读已经变成另一代，也使用最新且合法的快照。若需要逐次审计或作出不可逆业务操作，另用持久版本及业务事务核查。

```sh
sh labs/zookeeper-order-limit-watch/verify.sh --recreate
sh labs/zookeeper-order-limit-watch/verify.sh
```

依赖和安装方式同上。[回环服务、读回和判定代码](Verify.java) · [官方 Stat 与 Watch](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html#sc_zkStatStructure) · [Watch 语义](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html#ch_zkWatches)。

| 2026-12-21 Debian 13 x86_64 / JDK 21.0.13.1 / ZooKeeper 3.9.7 | 实测 |
| --- | --- |
| 先删，Worker 读到缺失，然后重建 | 4/v2 可接 3；缺失不可接 1；同路径 1/v0 且创建 zxid 不同，只可接 1 |
| 删建都完成后才刷新 | 读到新一代坏值，拒接；修改成 2/v1 后接 2、拒 3 |
| 原单节点逻辑回归 | 一次性 Watch 丢失中间修改不丢当前值，读到 0/v3 后还能收到 4/v4 的新通知 |

只验证两个回环会话的串行读写和进程内决策，不是实际落单、会话过期、重连、跨集群或 SLA 验证。删建编排中的 `getData` 到 `exists` 瞬时竞争已在代码中处理，但未单独注入来证明。
