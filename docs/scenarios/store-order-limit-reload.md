# 门店接单上限：配置删掉或重建，Worker 怎样恢复？

**解决什么？** 门店把每次接单数量上限从 4 改到 1，中间删除并重建配置。同一路径的 `version` 从 2 回到 0。如果只接受更大版本，服务会继续按 4 放行，或者永远拒绝读取新配置。

**怎么用？** 有 ZooKeeper 时，让一个串行刷新循环用 `getData(path, watcher, stat)` 拿整份当前配置，通知只负责唤醒。缺失就暂停并用 `exists(path, watcher)` 等重建；恢复要重新读取并验证值。用 `czxid` 和 `version` 区分同一个 ZooKeeper 数据历史中的节点身份和节点内版本，不用旧节点的版本去拒绝新节点。

| 方案 | 适用条件和取舍 |
| --- | --- |
| 原生 Watch＋读回，建议配合补扫 | 适合已有 ZooKeeper、需要低延迟，允许健康检查窗口内短暂滞后。采用双节点协议时见[短断、会话过期和无通知补读](#worker-session)。单次刷新见 [接入与实测](../../labs/zookeeper-order-limit-watch/README.md#recreated-limit) 和 [JDK／ZooKeeper 代码](../../labs/zookeeper-order-limit-watch/Verify.java)。 |
| 多人编辑且配置会被重建 | 用[独立管理版本和原子写入](#stale-edit)拦截旧编辑页。需要多维护一个持久节点并约束全部写入方。 |
| 管理端保存后超时，需查证某笔写入 | 用[同事务持久回执](#write-receipt)。能区分原提交与后来修改，需要保留原请求和独立回执。 |
| 只定期读取权威配置 | 允许刷新周期内的延迟、想减少 Watch 管理时可选。需要为读取失败、无有效配置和过期配置定义暂停条件；本例未验证实际调度。 |
| 业务事务内核对规则 | 要求多个 Worker 共同限制累计接单量，或切换与落单必须有明确事务先后时，不能靠各实例的内存上限。[MySQL 结算限购](checkout-stock-reservation.md#spu-daily-limit)提供同库条件占用的独立参考，不是与这里的 ZooKeeper 联调。 |

接单前读一份完整不可变快照：合法 0、节点不存在或数据非法都不放行，监控应区分三种原因。配置端反复删建时保持暂停并重试；断线时暂停，短断重连后重新核对，会话已过期才换新会话。关键配置优先在原节点上修改；确实需要重建的管理入口还应防止旧写请求干扰新节点，预期 `version` 本身不能辨别重建前后的同号版本。

读侧删建记录见 [Watch 实验](../../labs/zookeeper-order-limit-watch/README.md#recreated-limit)。JDK 21.0.13.1 / ZooKeeper 3.9.7，2026-12-21 云端真实单节点及两个回环会话。模拟接单判定验证了原值 4/v2 可接 3、节点缺失拒绝接 1、重建值 1/v0 只接受 1，以及来不及处理删除通知时的坏值拒绝和修正恢复。不包含真实订单写入、多实例累计额度、会话故障或生产。

<a id="stale-edit"></a>
## 门店已改成每次只接 1 单，旧页面怎么又改成了 8？

**解决什么业务问题？** 旧页面打开时上限为 4、节点版本为 0。另一位运营重建同名配置，改成 1，版本又是 0。旧页面提交 8 时，只校验业务节点的版本会成功。Worker 即使及时刷新也会放行 3 单。

**建议怎么使用？** 优先在原节点上改值。必须允许重建时，给同一门店增加一个不随配置删除的管理节点，所有写入经同一套管理规则。编辑开始时保留两份版本，保存时通过一次 ZooKeeper `multi` 推进管理版本，同时修改或重建业务节点。读侧仍用 Watch 唤醒刷新。只读、无权约束所有写入方时，先治理写入口，单靠 Watch 不能防止覆盖。

| 环节 | 接入和验收 |
| --- | --- |
| 打开、保存 | 管理服务调用 [LimitEditor](../../labs/zookeeper-order-limit-watch/LimitEditor.java)。服务端保留原页面对应的门店与版本。重建后业务版本仍为 0，管理版本已从 0 变 1，旧修改和旧重建都被拒绝。 |
| 并发与恢复 | 两个管理会话按同一基线竞争，只有一个成功。第二项条件不符时管理版本也不前进。冲突后重新加载并确认。响应丢失应先对账，不自动换新版本再写。 |
| 接单判定 | [三会话验证](../../labs/zookeeper-order-limit-watch/GuardedEdits.java)用 `observe` 核对两边最后修改事务。脚本单独写入合法 8，仅读业务节点会放行 3，成对读取则暂停。管理节点缺失禁止自动重置。 |

使用 JDK 21，运行 [sh labs/zookeeper-order-limit-watch/verify.sh --stale-edit](../../labs/zookeeper-order-limit-watch/verify.sh)。按[接入示例、输出与官方资料](../../labs/zookeeper-order-limit-watch/README.md#stale-edit)核对 `stale change+replace rejected`、`committed=1 conflict=1` 和 `guarded paused`。2026-12-22 在 macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7 单节点实测三条独立会话，另跑原 Watch 和删建回归。接单结果是进程内判定，未写订单。

保护依赖管理节点永不重建、同一数据历史、所有写者遵循协议。该模式未验越权删建、整体回档或跨机累计接单上限。保存后丢响应另见[按请求查证](#write-receipt)。若要限制多个 Worker 共同消耗的额度，应在业务事务中核对和占用。

<a id="write-receipt"></a>

## 保存门店上限时断线，同事后来又改了，怎么查我那次成功没有？

**解决什么业务问题？** 甲把门店上限从 4 改成 1 时丢了响应，乙后来又改到 8。甲要知道原来的请求有没有提交，同时保留乙的新设置。当前值和通知都无法证明某一次写入。

**建议怎么使用？** 需要按请求追溯的管理服务，用同一次 ZooKeeper `multi` 创建持久回执、推进管理版本并按原业务版本写入或重建。想防旧页面覆盖时可只用[双版本校验](#stale-edit)，但事后无法按请求查证。接单端断线后能否恢复要看[当前配置的重新核验](#worker-session)。

1. 在编辑确认时保存跨店唯一请求号、原门店路径、双版本、动作和目标上限，调用 [LimitEditor.submit](../../labs/zookeeper-order-limit-watch/LimitEditor.java)。同号并发仅提交一次，换值、换门店、换动作或换任一版本返回 `KEY_CONFLICT`。
2. 响应丢失后用原参数调用只读的 `lookup`。回执相符只证明原操作提交过。查不到、回执有改写痕迹或读取失败时保持待查，有限重查后交人工。不能换成新版本覆盖，也不能把现值相同当成功。
3. 要展示当前值，另读 `open()`。此法要求所有相关写入遵守版本规则、回执受保护且持续保留，存储成本随成功请求增加。旧操作没有回执时无法追补证据。

JDK 21，仓库根运行 `sh labs/zookeeper-order-limit-watch/verify.sh --write-receipt`。见[配置、调用与核对输出](../../labs/zookeeper-order-limit-watch/README.md#write-receipt)、[真实断连与并发断言](../../labs/zookeeper-order-limit-watch/WriteReceipt.java)及[重启入口](../../labs/zookeeper-order-limit-watch/Verify.java)。

2026-12-22，macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7。独立会话核对回执和两节点的写入事务一致。甲的原请求确认成功，重放后乙的 8 保持不变。另一次写入 0 后丢响应，单节点有序重启后仍可查证。合成配置，未验集群切主、回执归档、生产权限或真实落单。

<a id="worker-session"></a>
## 断线时门店把上限从 4 改成 1，重连后能直接恢复吗？

**解决什么业务问题？** 断线期间配置可能删建，断线前读出的 4 也可能比重连后的结果更晚发布。看到 `SyncConnected` 只能说明可以开始核对。

**建议怎么使用？** 已采用[管理版本](#stale-edit)时，接单入口只看本进程已核验的整份上限。处理断线或节点变化事件时先停接。短暂断开由原客户端重连，会话过期再新建。重新读回两条记录、核对最后写入事务并安装监听，确认本次读没有过期后才恢复。

- [接单判定与读结果失效](../../labs/zookeeper-order-limit-watch/LimitWorker.java) · [真实会话、补读与断言](../../labs/zookeeper-order-limit-watch/Reconnect.java) · [运行与结果](../../labs/zookeeper-order-limit-watch/README.md#worker-session)。准备 JDK 21，在仓库根执行 `sh labs/zookeeper-order-limit-watch/verify.sh --reconnect`。
- 2026-12-22 在 macOS 26.5 arm64、Corretto 21.0.5 和 ZooKeeper 3.9.7 单节点实测。短断后读到 1 才接 1 单，迟到的 4 被拒。长断后服务端临时节点消失，原会话收到 `Expired`，新会话核对后接 2、拒 3。另验新店尚无管理节点时，靠超时补读发现已初始化的配置。
- 回调尚未送达时仍可能用到旧值。示例不保证断网瞬间全店停接，不撤销在途订单，也未验证集群切主、真实落单或累计额度扣减。后台重试和人工核查不能自动重建丢失的管理版本。

<a id="snapshot-age"></a>

## 门店刷新线程卡住，ZooKeeper 还连着，旧上限能用多久？

**按业务允许的最大核验间隔停接。** 若门店宁可暂时拒单，也不能无限期沿用旧配置，在 [LimitWorker](../../labs/zookeeper-order-limit-watch/LimitWorker.java) 创建时传入正毫秒数。每次判定都检查快照年龄，超时直接拒绝。不要只靠刷新线程自己发起停接，它也可能卡住。

从发起成对读开始计时，网络等待和排队发布都占用有效期。超期结果不能延长旧上限。定期补读要早于到期，留出重试时间。恢复后重新核对两条记录再放行。断线仍按[会话恢复](#worker-session)立即作废缓存。若业务要求降额后绝不再按旧值写订单，需在权威写入点核验版本，单靠本地时限无法保证。

[双会话用例](../../labs/zookeeper-order-limit-watch/Reconnect.java) · [运行和证据](../../labs/zookeeper-order-limit-watch/README.md#snapshot-age)。2026-12-27，ZooKeeper 3.9.7、JDK 21，两个客户端都曾核验上限 4。停止补读的客户端仍连接但拒单，另一端重读后允许 4。降额并重新核验后两端只允许 1。单机实测，未验证跨机同步停接、集群切主或订单提交。
