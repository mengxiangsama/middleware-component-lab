# 循环任务领一次，超时重试为什么领到了下一轮？

**解决什么业务问题？** 累计值已经是 110，达到 10、20、30 等多个门槛，每次点击只领取当前一轮的全部奖励。领取第 1 轮后累计值不变，页面从 `110/10` 到 `110/20`。如果结果没返回，同一次点击重试不能把第 2 轮也领掉。

**建议怎么使用？** 在领奖接口携带稳定的 `requestId` 和页面展示的 `expectedRound`。奖励和进度同在 MySQL 时，用一个 InnoDB 事务锁定进度、先查原请求回执、再核对目标轮次，最后写发放明细、推进进度并写回执。每轮奖励唯一键仍要保留：它防止同一轮重复发奖，但不认识跨轮重试。

| 方案 | 什么时候用、代价是什么 | 证据 |
| --- | --- | --- |
| 只锁进度并给每轮每项奖励加唯一键 | 能串行发放，但执行时总取最新轮次，网络重试会被当成下一轮的新操作；不适用于本场景 | [旧做法对照](../../labs/mysql-repeatable-reward-claim/README.md#实测结果)，实际写了两轮 |
| 固定目标轮次 + 请求回执 + 同库三表事务 | 一点击一轮，客户端可保留请求标识；需要保存回执，热点会员/任务会串行 | [MySQL 8.0.46 实测](../../labs/mysql-repeatable-reward-claim/README.md)，含等待、重放和回滚 |
| 外部积分或券服务：本地记意图与 Outbox，消费端按操作幂等 | 无法用同一数据库事务提交奖励；需要待发、已发、结果未知及对账状态。只有外部服务确认后才按业务约定显示成功 | [回环 HTTP＋MySQL 实测](../../labs/mysql-repeatable-reward-claim/README.md#external-result-unknown)：已到账但回包丢失时查原号，不重发不跨轮。若[有流水但没加分](#missing-points-account)，核对入账证据。若[发请求前进程退出](#before-send-crash)，先核对再决定能否同号重提。仅验合成积分服务 |

## 接入项目

1. 查询进度时返回任务实例、累计值、可领轮次和门槛。一次新的点击生成新 `requestId`；连接中断等结果未知时，保留原请求内容重试，不要因页面刷新替换轮次或生成新标识。
2. 在 Java Service 的一个事务内执行 [示例 SQL 与顺序](../../labs/mysql-repeatable-reward-claim/README.md#事务顺序)。会员身份来自鉴权，不能信任前端传的会员 ID；任务按实例隔离，重新开放的周期用新实例 ID。门槛与奖励取服务端规则；本示例规则固定，不验证规则在线变更。
3. 原键原轮返回原回执。原键改轮是冲突；新键点旧轮提示重新查询，不自动改领下一轮。旧响应晚到时只能确认对应操作成功，页面最新分母从进度接口读取，不能被旧回执覆盖。
4. 锁冲突可能需要整笔事务有界重试；失败后用原标识和原轮申请。回执保留至少覆盖允许的重试窗口；清理后的旧请求仍不得自动转到当前轮。回执过期、死锁策略及周期重置不在本轮验证范围。

从仓库根运行 `sh labs/mysql-repeatable-reward-claim/verify.sh`。核对同一次点击重试仍显示原回执 `110/20`、只有用户主动领取下一轮才推进到 `110/30`、两笔并发只有一笔成功且发到一半失败不留孤儿流水。实例启动、版本和验证限制见[示例](../../labs/mysql-repeatable-reward-claim/README.md)。

## 还没点领奖，为什么第二轮就解锁了？

先看进度事件是否重复计数。商城 #42 加 6、抽赏 #42 加 5、各重投一遍：只按编号去重会剩 6，来源可空的唯一键可能让 4 条都入库、累计 22；按非空生产者＋原事件号＋任务作用域处理，正确是 11，只解锁第一轮。待核对的改量重投或缺来源不能当新事件。同一原事件发给两项任务，可以各生效一次。

[MySQL 8.0.46 进度入账验证](../../labs/mysql-repeatable-reward-progress/README.md) · [事务代码](../../labs/mysql-repeatable-reward-progress/progress.py)。`sh labs/mysql-repeatable-reward-progress/verify.sh` 实测同库并发重投、回滚重试及解锁效果。这不是上文的领奖重放验证，也没有连接真实消息或实际发奖。

<a id="voided-round"></a>

## 原轮记录作废了，为什么换新请求还不能领？

作废行仍占「会员＋任务实例＋奖励＋轮次」的身份。只查已领取会把作废当没领过，但同键插入仍报错；独立提交成功的奖励也不会被本事务撤销。按完整身份查作废状态，在发奖前拦下；同一旧轮不自动跳到下一轮。是否补发或扣回由业务先明确，不删除或重用历史身份。

[MySQL 作废实测](../../labs/mysql-repeatable-reward-claim/README.md#voided-round) · [可运行事务和验证](../../labs/mysql-repeatable-reward-claim/verify_void.py)。只验证已经作废状态、重放和下一轮，不等于已验证撤回、补发或外部钱包。

<a id="external-result-unknown"></a>

## 外部积分已经到账，但领奖端没拿到结果

先保留原操作号、原轮与应发积分，查确认前不推进轮次。原点击仍显示待核对，新键也不能领掉这一轮。若查原号说未见或回执内容不符，保持原状态；只在确认匹配后，用一笔本地事务收尾。[回环 HTTP＋MySQL 示例](../../labs/mysql-repeatable-reward-claim/README.md#external-result-unknown)区分服务已入账、本地未确认和真正的新一轮。

<a id="missing-points-account"></a>

## 有发奖流水但积分余额没增加，能直接补发吗？

先查原号及权威入账凭证，暂停推进和补发。确认积分服务支持原号幂等、未到账且已获授权后，才用原号和冻结的奖励重提。对方已入账只是丢回包时，走[查原号确认](#external-result-unknown)。同库奖励仍优先用一笔本地事务。

能控制积分服务时，在[积分入账事务](../../labs/mysql-repeatable-reward-claim/verify_external.py)中锁定会员余额，检查原号和载荷。新操作缺账户就拒绝，更新必须影响一行，并回读确认实际增量。异常时流水和余额一起回滚。领奖侧保留原轮待核对，旧流水无入账凭证时转人工，不能靠新建零余额账户或更换请求号解锁。

按[依赖和实测结果](../../labs/mysql-repeatable-reward-claim/README.md#missing-points-account)执行 [`sh labs/mysql-repeatable-reward-claim/verify.sh --external`](../../labs/mysql-repeatable-reward-claim/verify.sh)。2026-12-15 在 macOS arm64 用 MySQL 8.0.46、PyMySQL 1.1.2 与回环 HTTP 联调。第三轮应加 15 分，账户缺失、加 0 分或加 1 分都停在 `110/30`。恢复测试账户并按原号重提后余额从 15 到 30，进度只到 `110/40`。仅验证合成服务，未联调实际账户审批和历史补账。

<a id="external-authorization-void"></a>

## 积分还没发出，撤回审批和 Worker 领取谁先生效？

**两条路径争同一个原意图。** 发送资格未提交时可原子撤回并保留原轮；已经进入结果未知后，即便查原号是 404，也不能宣布撤回。只控制单库奖励时无需引入外部发送边界；外部已发则走[核对原操作](#external-result-unknown)，不要换号或自动扣回。

[用法和命令](../../labs/mysql-repeatable-reward-claim/README.md#external-authorization-void) · [撤回表](../../labs/mysql-repeatable-reward-claim/external-void.sql) · [撤回事务](../../labs/mysql-repeatable-reward-claim/cancel_external.py) · [并发与 HTTP 断言](../../labs/mysql-repeatable-reward-claim/verify_external_void.py)。MySQL 8.0.46＋回环 HTTP 实测发送先胜只发 5 分；撤回先胜时该操作零 POST，轮次未推进。仅合成授权，未验真实撤回或实际钱包。

<a id="before-send-crash"></a>

## 领奖进程在首发前被杀，积分查不到，两个 Worker 能一起补发吗？

**先保留原号、原轮和待核对状态。** 查到可信的到账回执就[按原号收尾](#external-result-unknown)。查不到也不能重置成待发、[确认撤回](#external-authorization-void)或换号。一旦首发资格提交，单看 404 无法区分没发出、仍在途和已入账但暂不可见。

只有核清未到账、业务明确批准重提，且积分端在整个重试窗口内能按原号和冻结内容幂等入账时，才让恢复 Worker 重读同一意图。缺少这些保证就留待对账。两份匹配的确认只推进一轮。奖励与进度同库时优先用[单事务回执](../../labs/mysql-repeatable-reward-claim/README.md#事务顺序)。

运行 `sh labs/mysql-repeatable-reward-claim/verify.sh --before-send`。[强停、授权范围和并发断言](../../labs/mysql-repeatable-reward-claim/verify_before_send.py) · [接入与实测证据](../../labs/mysql-repeatable-reward-claim/README.md#before-send-crash)。2026-12-20 在 macOS arm64 用 MySQL 8.0.46 和回环 HTTP 验证。强停后零 POST、零流水，仍为 `110/10`。两个恢复线程同号提交两次，只有一笔 5 分，进度到 `110/20`。仅使用合成积分服务和测试审批。
