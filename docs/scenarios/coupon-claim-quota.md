# 发券：每人限领、活动总量和请求重放分开判断

**解决什么问题？** 活动剩两张，每人限领一张。A 并发的两个不同领券请求只应成功一个，B 还能领剩下的；如果 A 重试原请求，活动售罄后也要拿回原券。

**建议怎么使用？** MySQL 同事务锁活动、查原请求、检查会员已领和活动已发；只有真的新发券才增加成员和活动计数。服务端从会话确定会员和租户，用原请求号恢复成功回执，不能把会员重复请求换成扣总额度。

| 路径 | 要点 |
| --- | --- |
| MySQL 单活动锁 + 三个账目 | 推荐先实现。易查原请求且在一库提交，热活动吞吐需评估。 |
| 领券入口过早消失或停领后复现 | [按版展示与停领复核](#campaign-cache)处理缓存和旧页，已有成功回执仍可查回。 |
| 定向回流发券 | [名单与撤回](#targeted-audience)在发券前锁读当前资格，已领原券仍可查回。 |
| 定向授权消息有乱序和重投 | [按会员核对连续序号](#consent-events)，缺号或同号冲突先停该会员的新发。 |
| 预分配额度或异步排队 | 作大活动候选；要额外处理公平、回放和恢复，未验证。 |
| 注册自动发券、订单退券 | [CDC 重投](signup-coupon-cdc.md)和[原占用退还](order-unpaid-timeout.md#timeout-coupon-return)是不同路径；两个发券入口若共享额度，需要统一写入契约。 |

[真实 MySQL 运行结果与接入](../../labs/mysql-coupon-claim-quota/README.md) · [领券事务与争锁](../../labs/mysql-coupon-claim-quota/check.py)。示例不定义生产的额度字段、有效期与人工补发规则。

## 领取后计时：把每张券的截止时间随回执存下来

**解决什么？** 领取后 24 小时是每张券从自己领取时起算；固定截止则是所有同批券同一时点。改模板后重新提交原请求，不能把原券悄悄延长。

**怎么用？** 若规则只对新发券生效，同一 MySQL 事务保存券、配额、规则版本与计算好的 UTC 截止时间。原请求重试查回执，券包和结算消费这张券的截止；退回原占用也不续期。若业务要求明确追溯改期，应另外设计，不在读取旧券时重算。

[真库运行与结果](../../labs/mysql-coupon-claim-quota/README.md#grant-validity) · [事务和断言](../../labs/mysql-coupon-claim-quota/verify_validity.py) · [有效期表结构](../../labs/mysql-coupon-claim-quota/validity.sql)。原配额实验没有涉及有效期；这个追加实验只验证同库发券和简化消费 SQL。展示分页见[券包到期](coupon-wallet-expiry.md)，待付款订单取消见[同库退原占用](order-unpaid-timeout.md#timeout-coupon-return)。

<a id="validity-lock-clock"></a>

### 领券请求排队时跨过固定截止，还应该发券吗？

**按拿到锁后的时间判断。** 如果业务定义以实际受理为准，规则编辑和发券先锁同一活动。发券读取最新版本，再用**独立 SQL**取数据库当前时刻；不要在可能等锁的那条 SQL 同时取时间。若已经到期，回滚券和两份额度。已成功的同号请求仍返回原回执，不因过期变成失败。[MySQL 真实等锁、错误对照和复现命令](../../labs/mysql-coupon-claim-quota/README.md#validity-lock-clock) · [断言](../../labs/mysql-coupon-claim-quota/verify_validity.py)。

<a id="approved-members"></a>
## 回流券名单人数正确却换了会员，怎样避免错发？

若人数和会员号都没变却要核查排除依据，查[全量资格明细](#frozen-flags)。审批方已独立冻结同一租户、活动和批次的最终候选时，在圈人任务启用 `--approved`。先核对每个会员号和总人数，完全一致才输出。少人、多出会员或同数换人时整批暂停，核查来源后重跑。若只有单库实时规则，可直接按 SQL 筛选，不必为此复制一份清单。两种路径都要在[实际发券时复核当前授权](#targeted-audience)。

[Java 入口](../../labs/roaring-bitmap-coupon-audience/src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java) · [测试](../../labs/roaring-bitmap-coupon-audience/src/test/java/io/github/middlewarelab/roaringaudience/ReturnAudienceTest.java) · [命令与证据](../../labs/roaring-bitmap-coupon-audience/README.md#approved-members)。2026-12-25，RoaringBitmap 1.6.29，OpenJDK 25 实测，同数换人时标准输出为空，修正后两名候选按无符号编号输出。未联调审批系统或数据库发券。

<a id="targeted-audience"></a>
## 回流定向券发放前后，会员撤回同意

**解决什么问题？** 名单生成后有人退出，旧任务不能再发新券或扣额度。已经成功的请求重放仍要查到原券。

**建议怎么使用？** 同库简单条件可直接用 SQL 筛选。多组人群已有集合运算时，用 [RoaringBitmap](../../labs/roaring-bitmap-coupon-audience/README.md#targeted-audience) 生成候选，代价是整批数据传输和内存。两者都要在写入时复核。普通领券只需上面的配额路径。已发券作废、核销退款和跨库同步不在这里处理。

[资格与额度表](../../labs/mysql-coupon-claim-quota/schema.sql)按租户和活动隔离。[批处理入口](../../labs/mysql-coupon-claim-quota/verify_audience.py)把会员号和五个标志交给 [Java 筛选](../../labs/roaring-bitmap-coupon-audience/src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java)，回流与同意取交集，剔除退款、测试和屏蔽。[边界测试](../../labs/roaring-bitmap-coupon-audience/src/test/java/io/github/middlewarelab/roaringaudience/ReturnAudienceTest.java)覆盖无符号大号。[发券事务](../../labs/mysql-coupon-claim-quota/check.py)与撤回都先锁活动。误投普通活动要拒绝。按会员生成稳定请求号，先查原回执，再对新发锁读当前资格。撤回先提交则拒发，撤回回滚仍可领，发券先提交则保留原券。提交前断连按原键重试，重新拉名单不能替代查回执。

从仓库根目录调用[验证脚本](../../labs/mysql-coupon-claim-quota/verify.sh)，执行 `sh labs/mysql-coupon-claim-quota/verify.sh --audience`。普通用户、Python 3、curl、JDK 17+，使用独立临时库。2026-12-18 在 macOS arm64、JDK 21.0.5、PyMySQL 1.1.2、RoaringBitmap 1.6.29 与 MySQL 8.0.46 实测，四名候选中两名大号各得一张，活动已发 2，撤回的 12 和售罄时的 99 均未领。[命令、查账与实测输出](../../labs/mysql-coupon-claim-quota/README.md#targeted-audience)含依赖和限制。跨系统撤回和生产吞吐未验证。再次同意时见[旧批次处理](#consent-generation)。

<a id="consent-generation"></a>
## 回流用户撤回又重新同意，旧名单还能发券吗？

**先看授权范围。** 授权由异步消息同步时，先检查[顺序和缺号](#consent-events)。若只要求发放时符合资格，原方案允许再次同意后按旧名单发券。若退出即终止原报名，建议在圈人时冻结同意版本。多一份批次存储，换来可查的发放来源。普通抢券无需引入这条流程。

1. [建表](../../labs/mysql-coupon-claim-quota/schema.sql)时固定 `targeted=2`，同意状态每次切换都推进版本。[同一次查询](../../labs/mysql-coupon-claim-quota/verify_audience.py)读取标志与版本，RoaringBitmap 只计算候选人。用 [freeze](../../labs/mysql-coupon-claim-quota/verify_consent.py) 保存原版本，不能等位图算完再补读。批号重复时查原批次，不重建。只允许建批流程写入候选，防止事后追加成员。
2. [发券事务](../../labs/mysql-coupon-claim-quota/check.py)先按原请求找回执。新发必须锁读当前资格，并匹配同活动、同批次的会员和版本。发放前已撤回又同意则返回 `stale_consent`，不扣额度，重新圈人后用新批次继续。重试保留原请求号，已成功只查回原券，可从券记录核对首发批号，不再次占用。已发券的作废另行处理。
3. 普通用户、Python 3.9+、curl、JDK 17+，从仓库根运行 `sh labs/mysql-coupon-claim-quota/verify.sh --consent`。[2026-12-18 实测与查账](../../labs/mysql-coupon-claim-quota/README.md#consent-generation)中 MySQL 8.0.46 和 RoaringBitmap 1.6.29 真实联调。旧版本 1 与当前 3 不符时为 0 张，变更回滚后原批仍有效，跨批并发后两名会员共 2 张。批次 10 查回批次 13 发出的券，实际发放来源仍记 13。同意版本只跟踪同意状态，退款等条件按当前值判断。仅验证同库合成数据，未覆盖外部授权中心同步延迟。

<a id="consent-events"></a>

## 授权消息乱序，回流券旧名单该停发还是继续？

**先看消息能否排出完整顺序。** 同一个会员第 1 条同意、第 2 条退出、第 3 条又同意。如果第 3 条先于第 2 条到达，只看最后一次同意会让旧报名继续发券。建议先停该会员的新发，补齐后重新圈人。原请求若已成功，仍可查回原券。

- 只有同库顺序写入时，沿用[本地同意版本](#consent-generation)。只有在权威来源按租户、活动、会员从 1 连续编号，且可按原号补交时，才用下述事件方案。没有缺号也无法证明最后一次撤回已经送达。要求立即生效时需另行协调权威确认和发券。
- 在[授权消息接收端](../../labs/mysql-coupon-claim-quota/consent_events.py)按原序号保存。缺号暂停，同号异值保留该序号的两种授权值并停发，事务提交后才确认收件。重放旧同意不会覆盖已收到的退出。补齐后找到最近一次退出，后面连续同意的起始序号就是本次报名版本。
- [建批](../../labs/mysql-coupon-claim-quota/verify_consent.py)时用 `policy=3` 冻结版本，RoaringBitmap 只筛候选。[发券事务](../../labs/mysql-coupon-claim-quota/check.py)先查回执，再锁读事件和当前资格。缺号时不扣额度，补齐后若版本变化，原批返回 `stale_consent`，新报名必须重新入选。

从仓库根运行 `sh labs/mysql-coupon-claim-quota/verify.sh --events`。见[依赖、接入与查账](../../labs/mysql-coupon-claim-quota/README.md#consent-events)及[争锁和断连测试](../../labs/mysql-coupon-claim-quota/verify_events.py)。2026-12-20 在 macOS arm64、MySQL 8.0.46 与 RoaringBitmap 1.6.29 真实联调。会员 12 的批次 21 失效，缺号期间未入选 22，批次 23 并发只发一张。仅用合成事件和小规模全量历史，未连接真实授权中心或消息队列。

<a id="consent-tail"></a>

## 本地授权连续，但最后一次退出没送到，怎样挡住旧名单？

**先确认能否独立取得授权中心的末号和原观测时间。** 同意 1 后退出 2，只到 1 时，[单路缺号检查](#consent-events)看不到遗漏。能独立读取末号并允许一定延迟的活动，可在建批和实际发券时都对账。若授权和发券在同库按顺序变更，优先用[本地版本](#consent-generation)，省去第二路观测与时钟依赖。

- [接收端](../../labs/mysql-coupon-claim-quota/consent_events.py)按租户、活动和会员保存授权事件与独立末号。缺观测、末号不一致、冲突、未来时间或观测已满 60 秒都暂停新发。按原号补交或重新向源端读取，重送旧观测不续期。冲突需权威裁决。
- [建批](../../labs/mysql-coupon-claim-quota/verify_consent.py)用 `policy=4`，RoaringBitmap 筛人，MySQL 保存报名版本。[实际发券](../../labs/mysql-coupon-claim-quota/check.py)先查已发回执，再锁读并在等锁后检查时效。退出后重新同意须新批次。相同请求查原券，新增核对记录与券和计数一同提交。
- **两路都迟到时仍可能先发。** 60 秒只是示例观测有效期。撤回要立即生效时，需权威端协调撤回和发券顺序，库内未验证这种保证。

从仓库根运行 `sh labs/mysql-coupon-claim-quota/verify.sh --tail`。见[依赖与逐项证据](../../labs/mysql-coupon-claim-quota/README.md#consent-tail)和[争锁、断连及查账](../../labs/mysql-coupon-claim-quota/verify_tail.py)。2026-12-23 在 macOS arm64 联调 MySQL 8.0.46 和 RoaringBitmap 1.6.29。末号 2 先提交时旧批被阻止，补齐后会员 12 只从批次 23 发一张。会员 13 先发后收到新末号，原券保留。会员 17 等锁过期被拒，刷新后提交前断连未扣额。活动 6 最终两张券和两条核对记录。使用合成授权输入，未接真实授权中心。

<a id="publish-review"></a>

## 一人停领，另一人保存旧文案，为什么活动又开了？

先查活动表。若旧稿把开放状态写回，删 Memcached 无法解决。单机 SQLite 后台建议发布时校验审批所见版本，更新与成功回执一起提交。抢写失败重新审批，提交繁忙可原请求重试，旧成功回执只证明历史结果。需要总量约束再看[配额事务](#lifecycle-global-quota)。

2026-12-24，Memcached 1.6.46 与 SQLite 3.50.4 联调。停领 v2 后旧稿被拒，缓存 v1 仍在但不能领。重审开放 v3 后重试停领返回历史 v2，仍只有一张 v3 券。未验证跨机或强制停领优先。[命令与证据](../../labs/memcached-coupon-expiry/README.md#publish-review) · [发布事务](../../labs/memcached-coupon-expiry/campaign.py) · [双连接验证](../../labs/memcached-coupon-expiry/verify_publish.py)

<a id="campaign-cache"></a>
## 活动缓存写成功却读不到，提前停领后旧页面还能领吗？

**解决什么业务问题？** 45 天领券活动写入 Memcached 就消失。改成绝对截止秒后，运营提前停领并删键，一次慢回填又挂出旧入口。重开时文案和规则可能已经变了。

**建议怎么使用？** 简单规则直接读权威库。已有 Memcached 且文案较重时，只缓存带版本的展示内容。相对秒最多 30 天，更长用明确的 Unix 截止秒，或缩短缓存周期。先看[过期参数和实际回读](../../labs/memcached-coupon-expiry/verify.py)，不能仅凭 `STORED` 判断写对了。

- **展示。** 发布端每次变更都推进活动版本。[查询端](../../labs/memcached-coupon-expiry/campaign.py)从 SQLite 读取当前版本、启停和截止，按版本取文案。回填或命中后再次核对，期间变化就丢弃结果。旧键尚在也不能重开活动。代价是每次展示仍要读权威库，无法撤回已经返回的页面。
- **领取。** 按账户与活动在同一写事务中先查回执。新领才查当前启停、截止和页面版本。写忙后原参数重试，停领拒绝新发，重开遇旧页需刷新确认。原成功请求仍可查回，已领券是否到期另查[券包展示](coupon-wallet-expiry.md)。多会员争最后一张按本页 MySQL 总量方案处理，活动复核需并入同一事务。
- **复现。** 普通用户、Python 3.11+、SQLite 3.38+ 和编译工具，从仓库根运行 `bash labs/memcached-coupon-expiry/verify.sh`。[命令、输出与核账](../../labs/memcached-coupon-expiry/README.md#campaign-cache) · [时序断言](../../labs/memcached-coupon-expiry/verify_campaign.py)。2026-12-20 在 macOS arm64、Memcached 1.6.46、SQLite 3.50.4 实测。无版本键被写回后，停领重试仍只一张。第 3 版重开拒绝第 1 版页面，重读新规则后发第二张。另验自然截止与重开文件后重放。仅单机单文件、每人一张，未联调 MySQL 总量、真实客户端或跨机发布。

<a id="promotion-cache-absttl"></a>

## 活动展示缓存切换 Redis 后，到期了还提示能领？

`DUMP` 不带截止时间，`RESTORE 0` 会变成长存键。恢复只对原本有期限的展示缓存，原子取原值与绝对毫秒截止，目标拒绝迟到包，并在不覆盖目标新缓存的前提下用 `ABSTTL` 保留原截止。提前撤券仍回权威版本；展示不能放行领券。

[接入](../../labs/redis-promotion-cache-absttl/README.md) · [取值](../../labs/redis-promotion-cache-absttl/capture.lua) · [恢复](../../labs/redis-promotion-cache-absttl/restore.lua) · [双 Redis 断言](../../labs/redis-promotion-cache-absttl/verify.py)。同机两个真实进程核对到期、迟到和目标已有新值；未验集群或真实领券。

<a id="lifecycle-global-quota"></a>

## 同一活动停领重开，已发两张还能剩几张？

**解决什么业务问题？** 三张券的活动已发两张，临时停领再重开。旧页面和旧后台指令可能晚到，不能把重开当重新发三张。

**建议怎么使用？** 用同一活动根行锁住启停版本和总额度。不动原发放与会员计数；先查同一会员的成功请求，才用当前版本校验新请求。总额仍是三张就只留一张。若业务想独立再发一批，建新活动。如果只有缓存界面恢复问题，见[版本化展示](#campaign-cache)，它不能代替发券校验。

运行 `sh labs/mysql-coupon-claim-quota/verify.sh --lifecycle`，见[依赖、运行和查账](../../labs/mysql-coupon-claim-quota/README.md#lifecycle-global-quota)与[真实争锁](../../labs/mysql-coupon-claim-quota/verify_lifecycle.py)。2026-12-21 在托管 Linux 用 MySQL 8.0.46 实测：停领提交拦新发、回滚允许新发，旧页面拒绝，重开只剩一张，争领后共三张且原请求回执未变。仅验证同库普通活动，未联调缓存、管理权限和实际调度。

<a id="cached-lifecycle"></a>

## Memcached 还留着旧活动页，重开会多发券吗？

**解决什么业务问题？** 停领时有旧页面请求在途，它晚到的缓存回填可能成功。重开后必须展示新文案，也只发剩余总量。

**建议怎么使用？** 版本缓存只提供文案，详情根据 MySQL 当前启停和版本选择对应键，读取后复核；领取在 MySQL 事务内先查原成功请求，再校验当前版本和余额。没有明确缓存收益，可直接用[同库活动方案](#lifecycle-global-quota)。

运行 `bash labs/memcached-coupon-expiry/verify.sh --mysql-lifecycle`。[依赖、流程与对账](../../labs/mysql-coupon-claim-quota/README.md#cached-lifecycle) · [联调代码](../../labs/mysql-coupon-claim-quota/verify_cached_lifecycle.py)。2026-12-21 用 Memcached 1.6.46、MySQL 8.0.46 真实联调：旧 v1 文案仍在，但停领不出页面，重开只用 v3；已发 2 张，两个会员争最后一张只发 1 张，原成功回执不变。不包括自然截止、真实客户端、缓存失联或主从切换。

<a id="redis-reconcile"></a>
## 领券活动冻结后余额只有 2 份，为什么可能还有 3 份可结转？

**建议** 短期预留和最终发券分开时，先[冻结旧代](#redis-freeze)，再由切换流程调用[只读核对](../../labs/redis-coupon-single-write/reconcile.py)。若只需确认某个请求是否预留过，直接按原代查回执即可。若全部由同一业务库裁决，优先按库内终态核算。

- 一代额度为 5，Redis 保留 2 份余额和 3 份预留回执。独立发券账确认 2 份已发，另 1 份已永久作废且允许回收，候选数才是 2 + 1 = 3。仅超时、状态未知或可能继续发放都不能按作废处理。
- 在发券端停止写入并封账后，按活动代、请求号、账户原文和数量逐一比对。总量吻合也可能换了领取人。缺回执、多回执、身份不符、仍在途或额度不平都暂停切换。查清原始凭证后重读两端，不自动补写 Redis 或再发一次。
- 只返回候选数，重跑不写新额度。实际启用要另做唯一发布与跨代去重。若封账会被修改、两端共同回档或来源不独立，单次比对不足以证明安全。

[命令与输出](../../labs/redis-coupon-single-write/README.md#reconcile) · [联调脚本](../../labs/redis-coupon-single-write/check.py)。2026-12-28，Redis 8.2.2 和 SQLite 3.50.4 本地四轮，真实回环实例与文件库使用合成数据。未接实际发券平台或新代发布。

<a id="redis-freeze"></a>
## 领券活动切换时，怎么让旧额度停扣，又能确认超时请求？

**建议** 已用单节点 Redis 做短期预留时，先用[管理端冻结脚本](../../labs/redis-coupon-single-write/freeze.lua)封存同一代的余量，再核对历史预留。仅停止页面入口或读一次余量仍有请求在途。若已由 MySQL 统一裁决限领与发券，应直接用同库活动状态控制，不必增加 Redis。

1. 管理端指定原活动代的 Hash。冻结与[预留](../../labs/redis-coupon-single-write/reserve.lua)在同一实例串行执行。5 份中若先成功预留 2 份，则冻结 3 份。冻结先完成则保留 5 份，新请求返回 FROZEN。
2. 冻结超时按原键重试。领取端按原代、原账户、原号、原量重查。回执匹配仍返回 RESERVED，异人或异量返回 CONFLICT。FROZEN 表示旧代已冻结且没有该请求号的回执，不能由此推断外部发券失败。回执有丢失可能时先停发对账。
3. 按权威发券和在途记录[逐笔核对可结转数](#redis-reconcile)后再决定是否开放新代。不要把旧请求改投新代，也不要把冻结数直接当成新代配额。单节点封存无法代替跨代去重和切主恢复。

[运行命令与输出](../../labs/redis-coupon-single-write/README.md#freeze) · [并发验证](../../labs/redis-coupon-single-write/check.py)。2026-12-28，Redis 8.2.2 本机四轮共 64 次预留与冻结竞争，冻结余量加成功预留量始终等于初始额度。未联调真实发券或新代启用。

<a id="redis-account"></a>
## 领券只剩一份，两个账户同号怎么都显示预留成功？

仅按请求号和数量匹配时，另一账户也可能拿到成功回执。短期预留用[账户绑定脚本](../../labs/redis-coupon-single-write/reserve.lua)，服务端传入可信账户，按活动代和请求号查回执。同账户同量可重放，换账户或数量返回冲突。新请求才检查余量，最后[一次写入](#redis-quota-single-write)。需要每人限领或长期可追溯的发券结果，仍用本页 MySQL 事务。

新代用 remaining_v2，不能复用无账户的旧回执。超时按原代原请求重查。切换前先[冻结旧代并核对在途预留](#redis-freeze)，不能按新请求再扣。见[参数、恢复与证据](../../labs/redis-coupon-single-write/README.md#account)及[并发验证](../../labs/redis-coupon-single-write/check.py)。

从仓库根运行 `sh labs/redis-coupon-single-write/verify.sh`。2026-12-28 在 macOS arm64 用 Redis 8.2.2 单节点实测，两个账户同号仅一方成功，另一方冲突。异号竞争剩一份时另一方售罄。同账户原样重试只扣一次。未接实际发券、账号系统或集群。

<a id="redis-quota-single-write"></a>
## Redis Lua 报错后，为什么活动余量还连续少了两次？

不要把 Lua 原子执行理解为脚本报错会回滚。先扣两份再写回执时，旧格式的回执键可能导致第二步报错；同号重试仍然找不到回执，会再次扣减。Redis 做短期预留时，一代活动的余量和请求回执可放进同一个 Hash，完成格式、旧回执、余量检查后，只用一次多字段 `HSET` 一起写。发券和每人限领仍以同库事务为准。

[Redis 8.2.2 实测和运行命令](../../labs/redis-coupon-single-write/README.md) · [预留脚本](../../labs/redis-coupon-single-write/reserve.lua)。错误路径余量 5→3→1，没有回执；改用单次写后同号重放仍是 3，且只留一条回执。这是进程存续期间的合成预留测试，不保证宕机持久。

<a id="frozen-flags"></a>
## 定向发券排除原因被改，为什么候选名单仍相同？

已经因退款被排除的人即使撤回同意，仍不会出现在候选中。要复核审批依据，在输出前用 [RoaringBitmap 对照全量冻结行](../../labs/roaring-bitmap-coupon-audience/src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java)，再核对最终批准号。发生变化时停止发布，合法变更须重新审批。不能用旧快照替代[发券时的授权核对](#targeted-audience)。

[运行命令与结果](../../labs/roaring-bitmap-coupon-audience/README.md#frozen) · [断言](../../labs/roaring-bitmap-coupon-audience/src/test/java/io/github/middlewarelab/roaringaudience/ReturnAudienceTest.java)。2026-12-29，RoaringBitmap 1.6.29，实测只验批准号会输出 12，增加明细检查后拒绝整批。未连接真实审批和发券服务。
