# ZooKeeper 一次性 Watch：把通知当作刷新信号，不当作变更流水

## 解决什么问题，怎么使用

门店接单上限开始是 5。运营先改成 8，随后在应用重新监听前又改成 12 和 0。Worker 不应把第一条通知当成一条完整的业务命令，也不能假定每个值都有通知。用 ZooKeeper 原生客户端的 `getData(path, watcher, stat)` 同时读取当前配置和注册下一次监听；消费通知后再读最新值和版本。

需要 JDK 21、curl、SHA-512 工具和 Apache 下载站网络。从仓库根目录运行：

```sh
sh labs/zookeeper-order-limit-watch/verify.sh
```

脚本按 ZooKeeper 3.9.7 官方 SHA-512 校验发行包。基础 Watch 和删建用例启动真实单节点与两个本机回环会话，不依赖 Docker。防旧页面覆盖使用[三会话模式](#stale-edit)。管理端保存时断线，见[写回执与重启核对](#write-receipt)。

## 在哪里接入

1. Java 使用 `org.apache.zookeeper:zookeeper:3.9.7`。管理端维护专用 znode、配置值和数据版本；样例用 `setData(path, value, expectedVersion)` 依序写入。生产应配置鉴权和 ACL，本例开放 ACL 只用于隔离的回环夹具。
2. 订阅端用一次 `getData(path, watcher, stat)` 覆盖当前读取和安装 Watch，不先做无 Watch 的读取再分一次另行订阅。校验配置后以完整快照更新 Worker。回调只发刷新信号，耗时逻辑交给业务线程。
3. 标准 Watch 是一次性的。收到通知后重新执行有 Watch 的读取。间隔中可能漏掉逐次变化；本例版本从 1 到 3，但当前可直接恢复到 0，按业务暂停接单。恢复后再次收到新通知并读版本 4。需要逐条审计时另存持久化变更记录，不从 Watch 推导历史。
4. 断线期间配置可能变化，见[暂停接单、过期重连与定时补读](#worker-session)。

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

本节删建用例只验证两个回环会话的串行读写和进程内决策，不是实际落单、会话过期、重连、跨集群或 SLA 验证。删建编排中的 `getData` 到 `exists` 瞬时竞争已在代码中处理，但未单独注入来证明。

<a id="stale-edit"></a>
## 门店上限重建后，旧编辑页还能把 1 改成 8 吗？

**解决什么业务问题？** 甲打开上限 4 的页面，乙删除配置并以 1 重建。同名节点的版本都是 0。甲迟到的 `setData(..., 0)` 仍会成功，Worker 可能一次放行 3 单。读侧重新安装 Watch 可以看到这个错误值，无法阻止写入。

**建议怎么用？** 能原地改值就避免删建。如果管理端必须支持重建，保留一个**不随配置删除的管理节点**。用一笔 ZooKeeper `multi` 同时推进管理版本和修改配置。提交时使用编辑开始时留存的两份版本。若还需要逐条审计或全店累计限额，先看[场景与替代方案](../../docs/scenarios/store-order-limit-reload.md#stale-edit)。

### 管理端和 Worker 怎样接入

使用 JDK 21 和 `org.apache.zookeeper:zookeeper:3.9.7`。[LimitEditor](LimitEditor.java) 用 `/store-42-order-limit` 存每次接单上限，`/store-42-order-limit-revision` 存固定格式标记。后者每次成功写入都用 `setData` 更新，正文不变，数据版本仍会加一。下文用 `r` 表示管理版本，用 `v` 表示配置版本。

1. **新店初始化**时由受信任的管理服务调用一次 `provision(4)`，两节点同事务创建。现有门店先停旧写入、核准当前值并迁移，两边须有同一次写入记录。缺一个节点时禁止自动补建。示例不包含线上迁移。
2. **打开编辑页**时调用 `open()`。读取管理标记和配置，只有两边 `Stat.mzxid` 相等才接受。这是对两次读取结果的复核，不能把两次普通读取视为原子快照。若读取跨越发布，重新读整组。持续不一致要核查绕行写入和恢复历史。
3. **保存**时由服务端取回绑定门店、操作者和原确认内容的 `Base`。页面只引用那次编辑。禁止信任客户端任填的版本、用 `-1` 跳过校验或在冲突后自动换成新版本。`change` 的第二项按旧 `v` 修改值。`replace` 则按旧 `v` 删除、再创建，配置回到 v0。两条路径的首项都按旧 `r` 写管理节点，任一条件不符则整笔不生效。
4. **接单前**，由单一刷新循环用 `LimitEditor.observe(zk, path, wake)` 校验两份数据并安装一次性 Watch，按已验证的完整快照判定。监视两条路径，回调只唤醒刷新。主动停接 0 与缺失、错配、非法值都拒绝请求，生产应分别记录。遇到读取异常或无法确认连接状态也应暂停，恢复后重新读取核验。夹具手动驱动刷新，未验证生产刷新调度。

```java
// zk 是管理服务会话，acl 由受控策略提供。示例路径已初始化。
LimitEditor editor = new LimitEditor(zk, "/store-42-order-limit", acl);
LimitEditor.View page = editor.open();
// 在后续提交请求中取回服务端保存的这次编辑基线。
editor.change(page.base(), 2);
// 仅当操作意图是重建时，改用 editor.replace(page.base(), 2)。
```

同一次编辑只执行一个操作。收到明确的 `BadVersion` 时重新展示当前限制，让运营重新确认。连接中断或超时可能发生在提交后。不得因重试得到版本冲突就断言首笔失败。用持久操作回执核实，证据不足时暂停并转人工。本节的旧入口没有逐笔回执。需要追查原请求时看[带回执的写入](#write-receipt)。

### 复现与核对

在仓库根目录执行。脚本使用 curl 下载并核对固定的[官方发行包校验值](https://downloads.apache.org/zookeeper/zookeeper-3.9.7/apache-zookeeper-3.9.7-bin.tar.gz.sha512)。若已持有 `apache-zookeeper-3.9.7-bin.tar.gz`，可将 `ZOOKEEPER_ARCHIVE` 设为文件路径，使用同一 SHA-512 校验。需要 tar、sha512sum 或 shasum，以及路径中的 java 和 javac。无需安装 ZooKeeper。

```sh
sh labs/zookeeper-order-limit-watch/verify.sh --stale-edit
sh labs/zookeeper-order-limit-watch/verify.sh --recreate
sh labs/zookeeper-order-limit-watch/verify.sh
```

2026-12-22 在 macOS 26.5 arm64，Corretto 21.0.5，ZooKeeper 3.9.7 上运行。[三会话验收](GuardedEdits.java)复用[单节点和读侧判定](Verify.java)，两个管理端会话与一个 Worker 会话都走回环 TCP。首条命令关键输出节选如下。

```text
control: 4/v0 -> 1/v0 -> stale 8/v1, accepts(3)=true
guard: r0/v0 -> r1/v0, stale change+replace rejected, accepts(3)=false
rollback: r1/v0 unchanged, confirmed 2/r2/v1
race: committed=1 conflict=1 revision=3 winner=change
unpaired 8: plain accepts(3)=true, guarded paused
null paused, missing revision not recreated
```

- 对照组只核对 v0，旧页面保存成功。受保护组重建后 `czxid` 改变，管理版本从 0 变 1，旧页面修改和重建均失败。复读仍为上限 1，只接 1、拒 3。
- 用正确的 r1 搭配错误的 v7 提交修改与重建，两次都回滚，复读两节点不变。重新确认上限 2 后得到 r2/v1。
- 同一基线并发修改为 3 和重建为 0，只有一笔成功。`winner=change` 对应 3/r3/v2，`winner=replace` 对应 0/r3/v0。两会话和 Worker 核对同一个胜出结果，输出不要求固定赢家。
- 单独写合法的 8 时，原单节点读取会放行 3，成对核验会暂停。另验 null 正文不再使旧读取逻辑抛空指针，缺管理节点时不能继续写或自动初始化。原一次性 Watch 和删除重建回归均通过。

### 必须成立的前提

管理节点仅在同一份连续数据历史内有效。要限制父路径的创建、删除权限和节点写权限，只允许受控管理服务写入，重建时按正确策略设置 ACL。示例开放 ACL 只限本机夹具。旧进程若仍可单独删建配置并复用同号版本，或能删除管理节点，协议就不能保证拦住旧请求。`mzxid` 只用于发现读到的错配，写入条件仍然是两份版本。版本接近整数上限应提前冻结并迁移，禁止删掉管理节点归零。

本节只验证单节点配置提交和进程内判定。会话过期见[断线回读](#worker-session)。未覆盖集群故障、ACL 部署、整库回退、跨实例累计限额或真实订单事务。

[官方 Stat 与 Watch](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html#sc_zkStatStructure) · [Java multi](https://zookeeper.apache.org/doc/r3.9.7/apidocs/zookeeper-server/org/apache/zookeeper/ZooKeeper.html) · [版本检查实现](https://raw.githubusercontent.com/apache/zookeeper/release-3.9.7/zookeeper-server/src/main/java/org/apache/zookeeper/server/PrepRequestProcessor.java) · [官方多操作回滚与冲突测试](https://raw.githubusercontent.com/apache/zookeeper/release-3.9.7/zookeeper-server/src/test/java/org/apache/zookeeper/test/MultiOperationTest.java)

<a id="worker-session"></a>
## 门店断线期间从每次 4 单改为 1 单，连上后能直接接 3 单吗？

**解决什么业务问题？** Worker 断线前已读到 4，运营期间重建为 1。即使连接已经恢复，沿用旧上限或发布断线前在途的读结果都会多接单。

**建议怎么使用？** 已有[管理版本与成对提交](#stale-edit)的门店，在接单入口使用 [LimitWorker](LimitWorker.java)。处理断线事件就停接。连接恢复后仍等待读回两份有效数据。仅控制单个请求的正整数数量，跨实例累计扣减要另做[事务占用](../../docs/scenarios/checkout-stock-reservation.md#spu-daily-limit)。

### 接入步骤

1. 每家门店一份判定状态。由生命周期管理代码调用 `connect` 并负责关闭返回的客户端。首次连接、`Disconnected` 和 `SyncConnected` 都不直接放行。短时断连留给原客户端重连。确认 `Expired` 后丢弃旧客户端，建新会话。鉴权失败先核查权限。
2. Watch 回调只清空上限、作废旧读并唤醒刷新线程。由一个刷新循环用 `awaitChangeOrSweep` 等通知或超时，只有正常连接时才调用 `read().publish()`。读取沿用 [LimitEditor.observe](LimitEditor.java)，同时检查两节点的内容、最后修改事务并重新安装 Watch。网络读取不持有判定锁。
3. 每次读取领取本地序号。配置通知、会话变化、新读取或成功发布都会使旧序号失效。晚到结果返回 `false`，即使重新连上也不能复活旧值。旧客户端回调还要匹配本地会话代次。这里的序号只在本进程有效。
4. 每次接单前调用 `accepts(quantity)`。构造时还需传入[快照有效期](#snapshot-age)。无配置、错配、值非法、读异常和合法上限 0 都不放行。遇到旧结果或暂时缺失时有界重试并保留定时补读，持续错配需要核查写入口。只有确认是全新门店才由管理端初始化。已经存在的店缺少管理节点，禁止自动重建。
5. 若接单判定与落单之间不允许规则变化，必须在业务写入端再次校验。网络物理断开到客户端处理事件存在间隔，本例不撤销已获准的在途请求。需要限定最长陈旧时间时还须另设新鲜度检查。

### 复现与验收

准备 JDK 21、curl、tar 和 `sha512sum` 或 `shasum`。从仓库根执行。可通过 `ZOOKEEPER_ARCHIVE` 指定 Apache ZooKeeper 3.9.7 的原始二进制压缩包，[脚本](verify.sh)与在线下载使用同一校验值。

```sh
sh labs/zookeeper-order-limit-watch/verify.sh --reconnect
```

[回环验证](Reconnect.java)使用 [Verify](Verify.java) 启动的独立单节点。测试只移动该节点在回环地址上的监听端口并关闭测试连接，保留服务端和数据。管理端通过临时端口修改接单上限，Worker 只认识原端口。恢复原监听后，按客户端真实事件断言。

| 故障或操作 | 核对结果 |
| --- | --- |
| 断线期间重建为 1，原临时节点还在 | `short outage`。断开和刚连回都拒绝 1 单。旧的 4 不能发布，核验后接 1、拒 3 |
| 上限调到 3，随后再断开，期间改为 2 | 先观察 Watch 使旧结果失效并读回 3。第二次等待服务端清除该会话临时节点，恢复监听后观察 `Expired`，仍停接 |
| 新会话重新读取 | `new session: verified 2`。接 2、拒 3，旧会话未发布的 3 不能覆盖 |
| 只写业务节点为合法 8 | `unpaired 8 blocked`。核查后由测试管理端成对修正到 1，接 1、拒 2 |
| 新门店首次读时两个节点都不存在 | `missing on timed read`。先确认一次超时补读仍缺失，管理端初始化后另一次超时读回 2，未靠创建通知唤醒 |

2026-12-22 在 macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7 实测。请求会话超时 8000 毫秒，依据临时节点与客户端事件判定结果。补读间隔 150 毫秒仅用于小型夹具。已复跑默认、`--recreate`、`--stale-edit`。真实会话与配置操作，进程内接单判定。未测试集群切主、生产权限、无人值守长跑、写响应丢失或实际订单提交。

[官方会话与 Watch](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html) · [连接事件](https://zookeeper.apache.org/doc/r3.9.7/apidocs/zookeeper-server/org/apache/zookeeper/Watcher.Event.KeeperState.html) · [3.9.7 监听端口实现](https://github.com/apache/zookeeper/blob/release-3.9.7/zookeeper-server/src/main/java/org/apache/zookeeper/server/NIOServerCnxnFactory.java) · [官方会话用例](https://github.com/apache/zookeeper/blob/release-3.9.7/zookeeper-server/src/test/java/org/apache/zookeeper/test/SessionTest.java)

<a id="write-receipt"></a>

## 上限保存后断线，怎样查清这笔有没有改成？

**解决什么业务问题？** 门店原来每次接 4 单。甲重建为 1 时连接断开，乙随后改到 8。恢复时看到 8 无法判断甲有没有成功。同样，哪怕当前恰好是 1，也可能是另一人写的。

**建议怎么使用？** 对需要按操作号追溯的管理命令，把持久回执、管理节点和业务节点放进同一个 ZooKeeper `multi`。历史提交查回执，当前上限用 `open()` 或 [Worker 的成对读取](#worker-session)。只要防止旧页面误改且无需逐笔查询时，[双版本写入](#stale-edit)成本更低。见[场景选型](../../docs/scenarios/store-order-limit-reload.md#write-receipt)。

### 管理端接入

1. 使用 JDK 21 和 `org.apache.zookeeper:zookeeper:3.9.7`。已有双节点保护的门店沿用原配置，首次建店才调用 `provision`。另在门店树外**一次性**创建持久目录 `/order-limit-receipts`。只有可信管理服务能新建回执。禁止修改、删除、重建回执与重置管理版本。脚本的开放 ACL 仅限回环测试。
2. 鉴权后为一次确认分配跨门店唯一的请求号（1–64 位字母、数字、下划线或短横线）。发送前持久保存请求号、原门店路径、原管理版本、原业务版本、动作和目标上限。样例通过固定输入还原原请求，没接实际的操作单数据库。
3. 调用 [LimitEditor.submit](LimitEditor.java)。第一项创建 `/order-limit-receipts/<请求号>`，内容绑定原始意图。随后核对并推进管理版本，对业务节点按原版本执行 `CHANGE` 或 `REPLACE`。后者在同一事务内删除并同名重建。任一版本冲突都回滚本次全部操作。**先认领请求号**，已提交的重试才能在检查过时版本前找到原回执。

```java
// 管理服务持有已连接的 zk、受限的 acl 和打开编辑页时的 base。
var editor = new LimitEditor(zk, "/store-42-order-limit", acl);
var command = new LimitEditor.Write("edit-A", base, LimitEditor.Action.REPLACE, 1);
var result = editor.submit(command);  // 仅发起已授权的保存
```

若连接中断，待会话可用后，在原门店用保存的参数重建同一 `command`。调用 `editor.lookup(command)` 只查回执，再用 `editor.open()` 查询现状。不要取新的版本来补发旧请求。

| 结果 | 如何处理 |
| --- | --- |
| `APPLIED` / `CONFIRMED` | 本次事务成功，或完整原请求与已有回执相符。都只说明曾经生效。展示现在的上限需另读，不能把历史数值推给 Worker。 |
| `KEY_CONFLICT` | 这个请求号已对应不同内容，拒绝覆盖，检查来源。 |
| `UNKNOWN` | 回执缺失、非持久或有改写痕迹。保留原请求，限次重查，仍不明时人工核对。不能推断失败。 |
| `BadVersion` | 这次提交遇到版本冲突。独立的新编辑需重新确认并使用新号，先前不明的尝试仍要查证。 |
| 断连、超时、会话过期、读取失败 | 保持结果待查。恢复连接后再查，不能以当前值或 Watch 次数认定提交。 |

`lookup` 不会补写。只有原意图仍有效、回执保留与写入规则可靠且业务仍授权执行时，才可用原号原参重试 `submit`。第一次根本没送达时，重试可能成为首次执行。不能用重试代替查询，更不能为了查证而回写旧值。

### 复现和结果核对

依赖同本页开头。仓库根运行以下命令，另可设 `ZOOKEEPER_ARCHIVE` 指向脚本认可的官方压缩包。

```sh
sh labs/zookeeper-order-limit-watch/verify.sh --write-receipt
```

[两次启动入口](Verify.java)和[故障注入及业务断言](WriteReceipt.java)使用真实本机单节点与独立客户端。仅测试服务器在应用指定事务、回复客户端之前主动断开写连接。客户端实际收到 `ConnectionLossException`。另一会话在后续修改前确认回执的 `czxid` 与两个节点的 `mzxid` 相同。下面的 r 是管理版本，v 是业务版本。

```text
replace 4 -> 1: CONNECTIONLOSS; receipt and both nodes share one transaction r1/v0
fresh session: edit-A CONFIRMED 1; replay kept current 8/r2/v1
same value, no receipt: UNKNOWN; two stale writes rolled back; 5 key conflicts
same ID races: applied+confirmed, applied+conflict; advanced twice to r5/v4
change to 0: CONNECTIONLOSS; stopping before reconciliation
new JVM: pause and edit-A CONFIRMED, current 0/r6/v5, four receipts
rewritten receipt UNKNOWN; current unchanged
```

- 甲的回执确认原值曾改为 1，重放没有覆盖乙写的 8。另一条未发出的请求即使目标和现值相同也不能确认。分别用错误管理版本和错误业务版本提交，均未留下新回执。
- 同号并发两轮，每轮只有一笔变更。同号换门店、动作、任一版本或上限被拒。故意把回执和配置拆开提交，会被事务号核对拦住。
- 再把上限改为 0，提交后断连。第一个 JVM 正常关闭，第二个 JVM 从同一临时快照与事务日志目录启动，仍能确认两条历史请求。共四条回执，另两次普通修改没有使用回执入口。故意将一份回执原样写回后，其版本改变，返回 `UNKNOWN`。

**2026-12-22 实测**　macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7。使用官方发行包，命令结束清理临时目录。单节点有序重启，未验证掉电、集群切主、跨机回档、真实权限和订单写入。受信回执与配置须属于同一数据历史。删除后伪造同内容节点或整库回退无法由版本检查排除。每次成功提交会增加一个节点，适合低频管理变更。生产需先定义保留期、归档和过期请求处置，不能直接用作无限增长的审计库。

官方参考包括 [ZooKeeper 原子性和版本](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html)、[multi 与 getData](https://zookeeper.apache.org/doc/r3.9.7/apidocs/zookeeper-server/org/apache/zookeeper/ZooKeeper.html)、[连接丢失后的请求识别](https://zookeeper.apache.org/doc/r3.9.7/recipes.html)及[快照与事务日志](https://zookeeper.apache.org/doc/r3.9.7/zookeeperAdmin.html)。

<a id="snapshot-age"></a>

## 连接正常但门店长时间没补读，如何让旧配置自行失效？

[门店接单入口](../../docs/scenarios/store-order-limit-reload.md#snapshot-age)若要求定期确认配置，给每个进程的 [LimitWorker](LimitWorker.java) 传入最大有效毫秒数。只依赖 Watch 可以减少周期性读取，但不能发现刷新循环停滞。时限越短，短暂抖动导致拒单的概率越高。

1. 用 new LimitWorker(path, maxAgeMillis) 创建，按上节连接并串行刷新。read 在调用 ZooKeeper 前记录 System.nanoTime()，不跨进程比较时间。
2. publish 同时核对读取序号、连接状态和耗时。过期结果返回 false，不能用它重新计时。每次 accepts 也独立检查，年龄达到上限后连一单都不接。
3. 定时补读和通知共用一次校验逻辑，失败时限制重试并告警。重新读回有效值才恢复。接单判定本身不写库，无需反向扣减。已经放行的订单仍需业务层处理。

准备 JDK 21、curl 和 tar，在仓库根执行。脚本校验官方发行包并启动单节点回环实例，可通过 ZOOKEEPER_ARCHIVE 指向已下载的归档。

~~~sh
sh labs/zookeeper-order-limit-watch/verify.sh --reconnect
~~~

[Reconnect](Reconnect.java) 使用两个独立会话。测试用有效期 2000 毫秒，两端先允许 4，保持节点不变并等待 2100 毫秒，只给第二个客户端重新读回。第一端状态仍为 SyncConnected，却已拒绝 1 和 3，手中未发布的旧读也被拒绝。再将上限改为 1，两端重读后都接 1、拒 2。其余会话回归用 30000 毫秒。两组参数仅为实验值。

2026-12-27，macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7，两次输出均包含

    age: connected stalled=paused refreshed=4 late=false both=1

仅限制本进程从发起读取起的使用时间，不能证明服务器返回了全局最新值。未验证系统休眠、跨主机、订单事务和生产调度。

[ZooKeeper Watch 文档](https://raw.githubusercontent.com/apache/zookeeper/release-3.9.7/zookeeper-docs/src/main/resources/markdown/zookeeperProgrammers.md) · [客户端实现](https://raw.githubusercontent.com/apache/zookeeper/release-3.9.7/zookeeper-server/src/main/java/org/apache/zookeeper/ZooKeeper.java) · [官方 Watch 测试](https://raw.githubusercontent.com/apache/zookeeper/release-3.9.7/zookeeper-server/src/test/java/org/apache/zookeeper/test/WatcherTest.java)
