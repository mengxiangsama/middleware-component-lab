# 活动排行榜第五名同分，奖励名单选谁，重试会多出一批人吗？

**解决什么业务问题？** 活动发前五名奖励。前四名得分各不相同，会员 9 和 10 同为 100 分，并列第五。按榜单位置取五条，最后可能是 9。若运营承诺并列都入围，应有六份资格。若活动只有五席，先按已公布的同分规则选出一人。

**建议怎么使用？** 先约定分数、并列规则和可用名额。只展示榜单可以直接读有序集合。名单将交给发奖任务时，建议先核对已关闭的榜及其人数，确认候选和预算，再把同一期的入围资格一次写完。只在发布成功后交接下游。

| 条件 | 选择与取舍 |
| --- | --- |
| 第五名并列都入围 | 名次等于严格高分人数加一，9 和 10 都是第五。六人需要六个名额，只有五个就停止确认，交运营处理。 |
| 前三个不同分值全部入围 | [按分值分档](#score-tiers)，每档可有多名会员，预算按人数核对。需要逐人到账时见[分档续发](#tier-wallet)。 |
| 必须固定五席 | 示例按分数降序，同分时按数值 ID 降序，10 获得第五席。只在活动已约定这种规则时使用，其他规则需要对应的排序数据。 |
| 同分时先达到最终分数的人优先 | 用[权威流水定先后](#first-to-score)。适合只有正加分的全员榜，不能只看首次参与或消息到达时间。 |
| 已有 Redis 或 Valkey，只要排名预览 | [Redis 固定榜](../../labs/redis-award-cutoff-ties/README.md)适合榜单不再变化时分两次读。[Valkey 只读脚本](../../labs/valkey-warehouse-leaderboard-ties/verify.py)可一次取全分界组。两个引擎都能运行下述脚本。 |
| 只有名册中的会员才能参评 | [先核对成绩和资格，再定席位](#filtered-release)。先取全榜前几名再剔除不合格者，可能漏掉应入围者。 |
| 结榜后要阻止迟到加分，审批后还要能恢复 | [封榜流水与审批记录](#durable-closure)锁定整期原始依据。适合人数有限、能提供独立截止序号的活动。 |
| 批量导入改变了已批准的期次或请求号 | [阻止跨期覆盖和核对旧库](#history-guard)。审批冲突先暂停，不能靠删缓存重新发奖。 |
| 参赛资格受限，积分发到一半 | [按封存名册逐人续发](#filtered-wallet)。需要独立名册、审批记录和已发布的席位，不能按全榜重选。 |
| 全榜审批名单已发布，给每位入围者发积分 | [独立积分库按人发放与对账](#points-wallet)，适用于有原资格和专用奖励账户的小活动。 |
| 分页名单批准固定积分，单机同库整批发放 | [本地积分账本](#paged-points)，每人 100 分，旧资格不自动发放。 |
| 超过百人需要按会员查询已发布资格 | [整批发布与中断恢复](#paged-publication)，限同一 SQLite 文件，未接钱包。 |
| 超过百人只需留存审批决定 | [分页名单回执](#paged-approval)，须有独立封榜明细，不接发奖。 |
| 需要持久名单、预算检查和重试回执 | 选已有的一种引擎配合同机 SQLite。每期只接受一个决议，按原请求查结果。单机写入会串行，候选上限 100 人。 |

## 从运营预览到资格落库

1. 结榜服务提供租户、活动、期次、不可复用的冻结版本和独立的应到人数。预览接口调用[只读脚本](../../labs/valkey-warehouse-leaderboard-ties/cutoff.lua)，一次核对人数、找第 K 项分数、检查候选规模并读取所有不低于该分的会员。名额有限也要先取全并列组。
2. 在[确认服务](../../labs/valkey-warehouse-leaderboard-ties/award.py)中保留规则和候选。未提交时，缺榜、候选变动或超预算都不写资格。确认时在 SQLite 写锁内再查回执，保存本期唯一表头和逐人明细。并发同请求返回同一结果，换规则或版本不能重发一批。提交前失败用原请求重试，提交后即使榜单已删也能查回执。
3. 确认只生成入围名单。审批名单与资格一起漏人看[并列复算](#recheck-ties)。分页名单同库发分看[整批入账](#paged-points)。独立钱包区分[全榜续发](#points-wallet)和[按名册续发](#filtered-wallet)。按参与先后截取记录看[前后 N 次候选](draw-window-candidates.md)，固定浏览版本看[邀请榜翻页](invite-contribution-ranking.md)，手工补发积分看[资格和流水对账](loyalty-grant-reconciliation.md)。

## 运行与证据

从仓库根目录执行与现有引擎对应的一条命令。需 Python 3.11+（含 SQLite）、curl、tar、make 和 C 编译工具链。[脚本](../../labs/valkey-warehouse-leaderboard-ties/verify.sh)校验源码、构建并启动独立回环实例，无需本机已有服务。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey
```

2026-12-18，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。Redis 7.4.12 与 SQLite、Valkey 8.1.12 与 SQLite 分别实测通过。[Redis 原例](../../labs/redis-award-cutoff-ties/verify.py)与 Valkey 原例均回归。[联调断言](../../labs/valkey-warehouse-leaderboard-ties/verify_award.py)核对固定五席和并列六人，首行后退出为 0 份表头、0 条资格，提交后退出重放仍为 1 份表头、6 条资格。见[查账命令、关键输出和限制](../../labs/valkey-warehouse-leaderboard-ties/README.md#award-confirmation)。本段依赖外部给定的冻结版本和批准内容，未验证实际发奖、多机写入或集群故障。

<a id="paged-points"></a>
## 111 人名单要整批发积分，中断后如何避免重复？

同一租户单机活动、固定每人 100 分、允许同库串行写时，审批时明确批准积分，发布后按期次和请求号调用 [pay](../../labs/redis-award-cutoff-ties/approval.py)。回执与逐人流水同时提交，未知结果用原号重试。资格审批不能代替积分授权。已有独立 PostgreSQL 钱包的小榜看[逐人续发](#points-wallet)。

[接入、查询与证据](../../labs/redis-award-cutoff-ties/README.md#paged-points) · [进程中断与双连接断言](../../labs/redis-award-cutoff-ties/verify.py)。2026-12-25 Redis 7.4.12 核榜与 SQLite 3.50.4 本机账本联调。第 57 笔强退后无部分到账，恢复只入账 11100 分。未接外部钱包或消费系统。

<a id="paged-publication"></a>
## 111 人审批后删榜，资格发布中途退出怎么办？

已走下方独立审批路径时，用期次和原审批请求号调用 [SQLite 资格发布](../../labs/redis-award-cutoff-ties/approval.py)。一次事务写回执和全部席位。结果未知按原号重试，逐席比对，名单有差异先停发核查。仅审批无需逐人查询时可跳过。资格不代表钱包到账。

[接入与核验](../../labs/redis-award-cutoff-ties/README.md#paged-publication) · [崩溃与并发断言](../../labs/redis-award-cutoff-ties/verify.py)。2026-12-25 Redis 7.4.12 核榜后由 SQLite 3.50.4 存审批。删榜后第 51 席强退未留下部分资格，两个连接恢复只提交一次。未接实际发奖。

<a id="paged-approval"></a>
## 并列名单超过百人，确认后删榜还能查回执吗？

有独立封榜原件且只需留存审批时，用 [Redis 与 SQLite 审批示例](../../labs/redis-award-cutoff-ties/approval.py)。先对照全部成绩和所审名单，再按活动期次唯一写入。响应丢失先查本地回执，重复请求核对原内容。首次确认仍需冻结榜。不能与原有百人资格发布链同时使用。

[接入、查询与证据](../../labs/redis-award-cutoff-ties/README.md#paged-approval) · [竞争与重放断言](../../labs/redis-award-cutoff-ties/verify.py)。2026-12-25 Redis 7.4.12 与 SQLite 3.50.4 联调，111 人名单两请求仅一笔成功，落选者改分被拒，删榜后仍可查验。审批步骤未验真实授权与发奖。独立资格发布见上节。

<a id="paged-cutoff"></a>
## 并列第五名跨了七页，预算只差一人怎么办？

活动承诺同分都发且全员参评时，在不可变的 Redis 封榜上先按第 K 人的分数计算总人数，超预算整批停止，不能截掉最后一人。预算足够再[分段取名单并延续名次](../../labs/redis-award-cutoff-ties/cutoff.py)。要固定席数或取前几个分值档时另选相应规则。

[运行与输出](../../labs/redis-award-cutoff-ties/README.md#paged-cutoff) · [断言](../../labs/redis-award-cutoff-ties/verify.py)。2026-12-25 Redis 7.4.12 实测 107 人并列第五，需 111 份，预算 110 被拒。改变页大小及恢复缺员后结果一致。此步只预览，独立审批见上节。未验并发写榜或真实发放。

<a id="score-tiers"></a>
## 第一名并列，前三个分数档都奖励，谁能入围？

先确认是按人数、比赛名次还是不同分值。成绩 100、100、90、80、80、80、70，按第三人扩同分只取到 90，若奖励前三档则 80 分的三人也都入围。保留原比赛名次 1、1、3、4、4、4，预算仅五份时停止整批确认。

全员参评且不超过 100 人时，可用 Valkey 一次读冻结榜，对照独立成绩明细后，按分值选择，再用 SQLite 确认唯一名单。若只想按第 K 人扩同分，沿用[原预览](../../labs/valkey-warehouse-leaderboard-ties/verify.py)。[分档选人](../../labs/valkey-warehouse-leaderboard-ties/score_tiers.py) · [联调示例](../../labs/valkey-warehouse-leaderboard-ties/verify_tiers.py) · [接入与证据](../../labs/valkey-warehouse-leaderboard-ties/README.md#score-tiers)。

执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey`。2026-12-24，Valkey 8.1.12 与 SQLite 3.50.4 实测预算不足和首席写入失败均无残留，两线程确认只留六席，缓存删除后可用原审批查回执。此次仅验证分档资格。另见下方 Redis 路径的到账验证。

<a id="durable-closure"></a>
## 运营审批后宕机，缓存也没了，怎样按原榜继续？

**建议先确定谁负责封榜。** 已有可靠封榜及审批记录时，沿用上面的确认接口。缺少这些记录的小活动可用 [SQLite 计分、封榜与持久审批](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)，Redis 或 Valkey 任选一个提供榜单查询。换来可恢复的原始依据，代价是单机写入串行，每期最多 1000 条加分流水和 100 名参与者。

1. 计分服务逐条保存事件，结榜服务在同一数据库写锁内核对上游给定的最后序号与应到人数。缺第 6 条、多第 9 条时，即使总分相同也拒绝。关闭前先补齐，封榜后同一事件重投不重复加分，迟到的新流水会被拒绝。
2. 运营端只从冻结记录生成榜单，已有同版榜要核对全体成员和分数。用[分界脚本](../../labs/valkey-warehouse-leaderboard-ties/cutoff.lua)取全入围候选，批准时写入审核者、请求号、规则和候选。无审批、换规则或预算不足时不得生成资格。冲突缓存先隔离和查因，不能直接覆盖。
3. 资格任务按租户、活动、期次和审批请求号重试。审批后缓存丢失，从原冻结版恢复。资格已提交则直接查回执。[中断与竞争测试](../../labs/valkey-warehouse-leaderboard-ties/verify_settlement.py)覆盖审批后退出、写首行退出、提交后退出和并发审批。

从仓库根运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis` 或将最后一个参数换成 `valkey`，依赖见上文。[2026-12-18 查账 SQL 和输出](../../labs/valkey-warehouse-leaderboard-ties/README.md#durable-closure)分别联调 Redis 7.4.12 或 Valkey 8.1.12 与 SQLite 3.50.4，第一期审批后为 0 条资格，发布成功为 6 条，固定席位的第二期为 5 条。封榜输入与审核者为合成数据，未接外部审批、鉴权和实际发奖，不能证明上游没有同时漏报流水与截止序号。

<a id="first-to-score"></a>

## 最先参赛的人和最先到 100 分的人不同，最后一席给谁？

**看活动承诺。** 前四人都超过 100 分。9 先拿 20 分，8 和 10 相继到 100 分，最后 9 才补足。Redis 原始逆序会选 9，按数字编号会选 10，按先达分规则应选 8。若承诺并列都发就要七个名额。不能为省预算临时改规则。

**固定名额、全员参评且只有正加分时**，用[封榜服务](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)的 `seal_arrival` 核对权威连续序号与截止。Redis 一次取全分界组，[先达分规则](../../labs/valkey-warehouse-leaderboard-ties/arrival.py)按总分降序、同分按最后一次加分的业务序号升序。SQLite 保存审批与唯一席位，PostgreSQL [逐人入账](../../labs/valkey-warehouse-leaderboard-ties/wallet.py)。消息先到不代表先达分。有扣分或只有最终分数时缺少裁决依据，不能这样推断。

[运行、SQL 与实测结果](../../labs/valkey-warehouse-leaderboard-ties/README.md#first-to-score) · [资格重试](../../labs/valkey-warehouse-leaderboard-ties/verify_arrival.py) · [发到第四人后恢复](../../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)。从仓库根执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet`。2026-12-23 在 macOS arm64 联调 Redis 7.4.12、SQLite 3.50.4 与 PostgreSQL 17.8，原始积分相同但换了获奖者的计划被拒。两个执行者只补 8 的 100 分，9 和 10 的余额仍为零。仅验合成输入和本地专户，未接实际积分平台或负向调整。

<a id="points-wallet"></a>
## 排行榜的奖励积分发到一半，重跑怎样避免漏发或重复入账？

**建议先查资格和逐人流水。** 下文使用全榜审批。只有部分会员能参赛时看[按名册发积分](#filtered-wallet)。活动给每位入围者固定 100 奖励积分，和比赛得分无关。假设六人中前三人已到账，队列又投了整期任务。若积分库能对每人使用唯一业务键，且一笔事务内能写流水和改余额，就从已发布的原名单找差额，只给后三人入账。不能按“第几行跑过”推断到账。

| 已有条件 | 接入选择和代价 |
| --- | --- |
| 只需决定谁有资格 | 用[封榜和审批](#durable-closure)，Redis 或 Valkey 二选一。已批准但未发布时停止发放。 |
| 资格和积分同在 MySQL | 对照[按资格补发](loyalty-grant-reconciliation.md)的同库事务，少维护一份跨库计划。该例验证手工补发，未接排行榜。 |
| 已有独立的 PostgreSQL 奖励积分库 | 下述路径保留已完成的个人入账，整期允许短暂只发出一部分，前后两次对账要扫描租户流水。 |
| 第三方只返回“受理”或无法查原号 | 保留待核对状态，先查渠道原始凭证。可对照[循环领奖回包丢失](repeatable-reward-claim.md#external-result-unknown)，榜单现金支付和第三方发放未验证。 |

1. 排行服务用 Redis 生成候选，[结榜服务](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)在 SQLite 保存封榜、审批和资格。发放任务只传租户、活动、期次和审批号。[积分任务](../../labs/valkey-warehouse-leaderboard-ties/wallet.py)在同一只读快照内查原审批及完整资格，只认已发布的席位。固定五席时第六名不领，删榜也不重新排名。
2. 在 PostgreSQL 固定本期决议和每人分值，按会员核对席位、名次、积分，并对账专用余额。每人一笔事务，以租户、活动、期次、会员为唯一键。只有新流水才加分，账户不存在就回滚该笔。有人抢先占位，另查原记录，完全一致才认作重放。
3. 中断或锁等待超时后，用原审批号限次退避重试。两份任务都读到缺项也由数据库去重。发完重新查整期名单和余额，全部一致才报告完成。异人占位、错金额、余额与流水不符时停发查因。已生效的积分需另走核实和补偿流程。

在仓库根运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet`。依赖上文的构建工具，另需非 root 用户、pip、unzip 和支持 xz 的 tar。[测试代码](../../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)和[接入、查账 SQL 与完整输出](../../labs/valkey-warehouse-leaderboard-ties/README.md#points-wallet)可核对发放前后结果。

2026-12-18，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2 本机联调。第一期从 3 笔恢复到 6 笔，第二期固定 5 笔，两期 1100 分。仅验证零初始余额、只入账的专用积分账户和单机合成数据。未验证 Valkey 到积分库、外部鉴权、真实商户渠道、断电或两库共同回档。

<a id="eligibility-intersection"></a>

## 资格名单只是过滤，为什么 99 分也拿到 100 分门槛的奖？

已有 Redis 时，把固定版本的成绩和资格分开。Set 参与 ZINTER 默认 SUM 会贡献 1；显式给资格权重 0，再用成绩做门槛。用同一封榜版本核对计数，缺件不当作零资格。计数只能检查数量，交集只用于计算候选。需要确认时使用下方的过滤流程，不能把未过滤的全榜交给发放任务。

2026-12-18 真实 Redis 7.4.12 单节点：默认让 99 分 B 入围，修正后仅 100 分 A 入围，105 分但无资格的 C 排除。确认封板的空名单才返回空；未封、错版和漏键都失败。[最小接入和验证](../../labs/redis-award-eligibility-intersection/README.md) · [只读脚本](../../labs/redis-award-eligibility-intersection/eligible.lua) · [运行断言](../../labs/redis-award-eligibility-intersection/verify.py)。

<a id="filtered-release"></a>

## 资格名单人数没变却换了人，还能按原审批发放席位吗？

**先查原回执。** 本期已确认，按原批准内容核对并返回席位。未确认且名册不符，停止发布。仅看人数或总分都不够。会员 55 的 150 分在全榜最高，却没有资格。把有资格的 10 换成 55 后人数不变，按当前交集重选会换掉获奖人。

对于每份输入不超过 100 人、能独立提供两份封存明细的小榜，用 [Redis 只读脚本](../../labs/redis-award-eligibility-intersection/eligible.lua)一次核对全部成绩和资格，再求交集。[过滤与选席](../../labs/valkey-warehouse-leaderboard-ties/filtered.py)先过分数门槛再定分界，绑定名册和规则。[SQLite 确认](../../labs/valkey-warehouse-leaderboard-ties/award.py)按租户、活动、期次只接受一份决议。只需展示且两份输入可保证不可变时，可以只查交集。无独立资格限制时使用[全榜封榜与审批](#durable-closure)。

从仓库根执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis`。2026-12-20，macOS 26.5 arm64、Redis 7.4.12、CPython 3.13.7、SQLite 3.50.4。[运行断言](../../labs/valkey-warehouse-leaderboard-ties/verify_filtered.py)验证同人数换人和同总分改分均停发。并发确认只保存 10、9 两席，删缓存后仍可查回原回执。[依赖、核对输出与恢复](../../labs/redis-award-eligibility-intersection/README.md#filtered-release)仅覆盖单机合成输入与资格落库。若还要发积分，从封榜时就保存名册与审批，接入下节流程。

<a id="filtered-wallet"></a>

## 全榜第一没有参赛资格，按名册发积分到一半怎么续？

**先用原审批号查发布记录。** 只完成预览或审批时不能发分。已发布后，按原席位和积分流水逐人对账，即使 Redis 已停机也不重新选人。只存了[过滤后的席位回执](#filtered-release)却没有封存依据和原审批的旧库，不能直接接入。全员参评时可沿用[全榜流程](#points-wallet)。

1. 在 [SQLite 封榜与审批](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)里用 `seal_filtered` 同时固定计分截止、资格名册和门槛。[Redis 过滤](../../labs/valkey-warehouse-leaderboard-ties/filtered.py)遇到部分丢失或等量换人时停发，三个版本键全丢才从封存记录重建。
2. 发布后，[积分服务](../../labs/valkey-warehouse-leaderboard-ties/wallet.py)从同一 SQLite 读事务核对原审批与每个席位，再向 PostgreSQL 逐人写流水和余额。即使获奖者相同，已经开始发放的计划也不接受另一份门槛。冲突时暂停并核实，已发部分不会自动冲回。

从仓库根运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet`。2026-12-20 在 macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2 上[真实联调](../../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)。10 号到账后进程退出，两个任务只补了 9 号一次。两人各得 100，榜首 55 无资格、11 未达线，各为 0。[接入、运行与查账](../../labs/valkey-warehouse-leaderboard-ties/README.md#filtered-wallet)覆盖单机合成名册与专用奖励账户，未验外部审批、历史迁移或第三方冲正。

<a id="history-guard"></a>

## 批量补录后，两期奖励审批怎么变成了一份？

**先暂停发布和续发，按原期次与审批号核对独立归档。** 计分和审批重放走原接口。替换写入可能同时撞上第一期的主键和第二期的请求号，导致两份旧决议只剩一份。缓存缺失可以按[封榜记录重建](#durable-closure)，审批被覆盖不能靠重新排序恢复。

- 新库用[结榜服务](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)初始化。重复流水序号、重复封榜、同一期次或同租户占用审批号均不允许直接覆盖。合规重试由服务先核对原内容。错批要整体回滚。
- 旧库先在一致副本上[比对独立审批并升级](../../labs/valkey-warehouse-leaderboard-ties/upgrade_guards.py)。审批有差异、只有资格回执或结构不匹配时停止。已发一部分时，核对原资格及[逐人流水](#points-wallet)再补缺，不能按席位下标接着发。
- [运行、核对 SQL 与输出](../../labs/valkey-warehouse-leaderboard-ties/README.md#history-guard) · [旧库对照](../../labs/valkey-warehouse-leaderboard-ties/verify_history.py) · [中断续发](../../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)。2026-12-22 本机 SQLite 3.50.4 分别联调 Redis 7.4.12 和 Valkey 8.1.12，原号重放仍为两期 6 席和 5 席。Redis 路径另接 PostgreSQL 17.8，三人入账后拦住错号，随后只补三人。使用合成归档，未接真实审批系统或第三方钱包。

<a id="tier-wallet"></a>

## 排行榜前三档都发奖，第三档发到一半宕机怎么办？

如果按三个不同分值入围、每人固定奖 100 分，按原期次和审批号恢复。用 [分档规则](../../labs/valkey-warehouse-leaderboard-ties/score_tiers.py) 选出完整三档，保留比赛名次。并列第一占两个席位时，第三档可能是并列第四，不能再按名次截掉。

小榜全员参评时，在[封榜与审批服务](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)用 SQLite 保存记录，Redis 复核冻结榜。发布后由[独立积分库](../../labs/valkey-warehouse-leaderboard-ties/wallet.py)核对原计划与逐人流水，补缺后复查余额。只需要资格时用[分档确认](#score-tiers)。固定人数或按第 K 人扩同分用[原积分方案](#points-wallet)。不同档奖励不同见[按档发积分](#graded-wallet)。

2026-12-26，Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8 联调。进程在第四人提交后退出，拒绝两档替代计划，原计划只补 200 分，重试新增零。[运行及证据](../../labs/valkey-warehouse-leaderboard-ties/README.md#tier-wallet) · [验收代码](../../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)

<a id="graded-wallet"></a>

## 并列第一后下一名是第三名，该发第二档还是第三档积分？

先核对活动承诺。如果按不同分值分档，100、100、90、80 分中，90 分排第三却属于第二档。若每人奖励相同，沿用[固定积分](#tier-wallet)。按比赛名次给奖或多人平分一档奖池时，不套用下面的单人标准。

用 [GradedRule](../../labs/valkey-warehouse-leaderboard-ties/score_tiers.py) 在[封榜审批](../../labs/valkey-warehouse-leaderboard-ties/settlement.py)前固定档位单价、人数和积分上限。Redis 复核榜单，SQLite 保留规则和名单，[PostgreSQL 钱包](../../labs/valkey-warehouse-leaderboard-ties/wallet.py)按原案逐人补发。不能只看总额是否变化。

2026-12-26，Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8 实测。六人需要 1100 分，1099 分预算在审批时被拒。已发 800 后拒绝同总额换方案，原案补 300，重试不再增加。[运行命令及证据](../../labs/valkey-warehouse-leaderboard-ties/README.md#graded-wallet) · [逐人核对](../../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)

<a id="recheck-ties"></a>
## 审批与资格一致，为何并列第五仍少发？

恢复时可能把同一份残缺名单复制给多张表。采用并列全入围、保留完整封榜分数时，在发布和[本地积分入账](#paged-points)前调用 [checked_decision](../../labs/redis-award-cutoff-ties/approval.py)，由分数重算边界与所有名次。发现差异暂停整批，先核对原始封榜和已有流水。固定席位活动另用已公布的决胜规则。

[故障注入](../../labs/redis-award-cutoff-ties/verify.py) · [2026-12-30 Redis 7.4.12 与 SQLite 3.50.4 证据](../../labs/redis-award-cutoff-ties/README.md#recheck-ties)。若原始分数与名单一起被改成相符数据，仍需[独立封榜凭证](#award-archive)。

<a id="award-archive"></a>
## 封榜分数和名单一起回档，怎样避免按旧结果发分？

有独立留存的权威审批原件时，首次发放、失败重试和查询式重放统一调用 [pay_from_archive](../../labs/redis-award-cutoff-ties/approval.py)。先对照原期次、请求号、审核人、完整分数和规则，再提交本地积分。原件缺失或有差异就暂停，不能退回仅信任本库的 pay。仅有名单损坏而分数可信时可用[同库复算](#recheck-ties)。

[故障对照](../../labs/redis-award-cutoff-ties/verify.py) · [2026-12-30 Redis 7.4.12 与 SQLite 3.50.4 证据](../../labs/redis-award-cutoff-ties/README.md#award-archive)。适用本地固定积分，不解决发放流水丢失后如何判断外部到账。
