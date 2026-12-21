# 门店接单上限：配置删掉或重建，Worker 怎样恢复？

**解决什么？** 门店把每次接单数量上限从 4 改到 1，中间删除并重建配置。同一路径的 `version` 从 2 回到 0。如果只接受更大版本，服务会继续按 4 放行，或者永远拒绝读取新配置。

**怎么用？** 有 ZooKeeper 时，让一个串行刷新循环用 `getData(path, watcher, stat)` 拿整份当前配置，通知只负责唤醒。缺失就暂停并用 `exists(path, watcher)` 等重建；恢复要重新读取并验证值。用 `czxid` 和 `version` 区分同一个 ZooKeeper 数据历史中的节点身份和节点内版本，不用旧节点的版本去拒绝新节点。

| 方案 | 适用条件和取舍 |
| --- | --- |
| 原生 Watch＋读回，建议配合补扫 | 适合已有 ZooKeeper、需要低延迟，允许健康检查窗口内短暂滞后。定期补扫调度未实测。单次刷新见 [接入与实测](../../labs/zookeeper-order-limit-watch/README.md#recreated-limit) 和 [JDK／ZooKeeper 代码](../../labs/zookeeper-order-limit-watch/Verify.java)。 |
| 多人编辑且配置会被重建 | 用[独立管理版本和原子写入](#stale-edit)拦截旧编辑页。需要多维护一个持久节点并约束全部写入方。 |
| 只定期读取权威配置 | 允许刷新周期内的延迟、想减少 Watch 管理时可选。需要为读取失败、无有效配置和过期配置定义暂停条件；本例未验证实际调度。 |
| 业务事务内核对规则 | 要求多个 Worker 共同限制累计接单量，或切换与落单必须有明确事务先后时，不能靠各实例的内存上限。[MySQL 结算限购](checkout-stock-reservation.md#spu-daily-limit)提供同库条件占用的独立参考，不是与这里的 ZooKeeper 联调。 |

接单前读一份完整不可变快照：合法 0、节点不存在或数据非法都不放行，监控应区分三种原因。配置端反复删建时保持暂停并重试；断连/会话过期则按业务策略停下来、用新会话刷新再恢复，未实测断连。关键配置优先在原节点上修改；确实需要重建的管理入口还应防止旧写请求干扰新节点，预期 `version` 本身不能辨别重建前后的同号版本。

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

保护依赖管理节点永不重建、同一数据历史、所有写者遵循协议。越权删建、整体回档、会话故障和跨机累计接单上限均未验证。若要限制多个 Worker 共同消耗的额度，应在业务事务中核对和占用。
