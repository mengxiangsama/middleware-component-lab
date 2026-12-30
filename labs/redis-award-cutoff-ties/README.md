# Redis Sorted Set：奖励线同分时，前五个元素不一定是前五名

**解决什么问题：** 仓库绩效活动结算时前四名分数不同，第五名有两个 100 分用户 `9` 和 `10`。如果直接取有序集合前五项，Redis 用成员逆字典序把 `9` 放在 `10` 前；这既不是「并列都发」，也未必是「同分按数值 ID 大者优先」。

**怎么用：** 先定业务规则；在不再写入的结榜版本中用 `ZRANGE key 0 4 REV WITHSCORES` 从第 5 项找到最低入围分数，再用 `ZRANGE key +inf 100 BYSCORE REV WITHSCORES` 获取所有不低于该分数的成员（下界默认包含）。样例的 Redis 负责分数索引，业务层决定并列和奖励人数：

1. **并列都发**：按「严格更高分人数 + 1」排名，两个用户都是第 5 名，共六人获奖。
2. **固定五人，同分数值 ID 大者优先**：取回分界分这一整组后再按明确业务次序取足人数。ID 仅当业务定义为无前导零的十进制整数才可按数字解释；字符串 ID 不应用这种规则。样例验证 `10` 占第五席。
3. 榜单为空或不足五人时，不可无条件访问第 5 个元素；先由业务决定有效分门槛和不足名额的处理。结榜版本需在建立后冻结，否则两次查询之间分数变化会产生不一致。真实发奖还需按活动、冻结版本和用户持久化幂等，勿只依赖 Redis 查询。

## 确认名单后要防止重复生成资格

先看[排行榜奖励场景](../../docs/scenarios/leaderboard-award-cutoff.md)。[Redis 与 SQLite 联调](../valkey-warehouse-leaderboard-ties/README.md#award-confirmation)在只读脚本中一次取全分界组，再把已确认的候选和资格一起保存。2026-12-18 在 macOS arm64 另验 Redis 7.4.12、SQLite 3.50.4。两次读之间加分会按旧分界选中 4 人，同刻只读脚本选中 2 人。执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis` 可复现，含下方原例。未连接真实奖励系统。

## 运行

准备兼容的 `redis-server`、`redis-cli`（实测官方 Redis Open Source 7.4.12）及 Python 3。从仓库根运行：

```sh
python3 -B labs/redis-award-cutoff-ties/verify.py "$(command -v redis-server)" "$(command -v redis-cli)"
```

脚本启动自己的回环实例，关闭持久化、验证服务 PID，断言 Redis 返回固定五席、分界分全员及排名下标，用完关闭；没有接真实 Redis 或发奖系统。实测无门槛以下的 90 分用户；原始五席最后是 `9`，数值次序规则最后是 `10`，并列策略两者都是第 5 名。没有测试集群、构造冻结快照、发奖发送、写入并发或高并列量的性能。大量同分应分页处理冻结快照并评估奖励预算。

官方：[ZRANGE](https://redis.io/docs/latest/commands/zrange/) · [ZREVRANK](https://redis.io/docs/latest/commands/zrevrank/) · [官方有序集合测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/zset.tcl)

<a id="paged-cutoff"></a>
## 第五名并列 107 人，分页后怎样防止少发？

[场景与选型](../../docs/scenarios/leaderboard-award-cutoff.md#paged-cutoff)。活动承诺按第 5 人的分数扩到所有同分者时，先算所需人数，预算不足就停止预览。预算按人计，每人一份。若规则要求固定五席，应先定同分优先级，不能拿分页大小代替规则。

将[预览函数](cutoff.py)接在冻结完成后、审批前。调用方式见[可运行样例](verify.py)的 read。输入是全员参评的只读版本键、独立封榜人数 expected、目标席位 seats、预算人数 budget 和每页大小 page_size。样例用 redis-cli 的 RESP3 JSON 输出，要求会员 ID 为文本、积分为可精确表示的小整数。空榜单独处理，非空榜不足席位时本例取全员。

1. ZCARD 核对封榜人数。用 ZRANGE 逆序只取第 5 个元素，得 100 分。ZCOUNT 从 100 到正无穷，包含端点，得 111 人。预算 110 时先报错，不生成部分名单。
2. 按逆序下标取第 0 至 15、16 至 31 项，依次读到第 110 项。分数变化才用已读人数加一更新名次。跨页保留上一分数和排名，所有 100 分均为第五名。
3. 拒绝短页、重复会员、逆序异常和人数不符。出错时丢弃本次结果，核实冻结原件，恢复后从第一页重读。只返回完整预览，不写资格或发奖。计数相同无法排除换人改分，必须保证冻结期间不改写、不失效、不复用键。多次读取没有事务快照保证。

用上方命令运行。没有现成二进制时可从仓库根执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis`，需要 Python 3、curl、tar、make、C 编译器及网络。已有二进制可在 redis 后依次传入服务端和 CLI 的绝对路径。

2026-12-25 在 macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12 本机回环实例实测两次，另跑原封榜回归。112 人中 4 人高于 100 分、107 人恰好 100 分、1 人 99 分。两种页大小返回相同的 111 人与名次。移除未入围者也会因总数不符被拒，恢复原数据后名单一致。

```text
page=16 pages=7 winners=111 rank5=107 budget110=blocked page37=same
missing_nonwinner=blocked restored=identical
```

分页限制单次响应，客户端仍保留所有入围者。未测大规模性能、并发改榜或实际发奖。原 SQLite 确认流程上限 100 人，111 人的[独立审批回执](#paged-approval)不进入原发放流程。

[分段读取](https://redis.io/docs/latest/commands/zrange/) · [边界计数](https://redis.io/docs/latest/commands/zcount/) · [官方用例](https://raw.githubusercontent.com/redis/redis/7.4.12/tests/unit/type/zset.tcl) · [发行校验](https://raw.githubusercontent.com/redis/redis-hashes/master/README)

<a id="paged-approval"></a>
## 111 人名单确认后丢了响应，删榜后还能查到吗？

[场景选型](../../docs/scenarios/leaderboard-award-cutoff.md#paged-approval)。只查看名单时用上方预览。需要留存审批决定且已有可信的全量封榜成绩时，在审批服务接入 [approval.py](approval.py)。此步骤只存决定，随后可[发布本地资格](#paged-publication)。原百人以内的资格发布和钱包流程仍单独使用，不能让两条链同时批准同一期。

1. 部署时用 initialize(path) 建 SQLite 文件。每期使用全局唯一的 round_id，包含租户、活动和期次，版本放在 Redis key 中。审批请求号全局唯一。审批人身份、封榜成绩 frozen、席位和预算由可信服务提供，不能从待验缓存反推。
2. [调用示例](verify.py)的 decision 携带审核过的完整会员和名次数组。全员参评，积分为非负且小于 2 的 53 次方的整数。按积分降序、同分按文本 ID 逆序展示，同分同名次。先按原件重算并比对所审名单，再用[分页查询](cutoff.py)核验 Redis，连落选者的分数也逐页对照。缺行、换人或改分先停下查封榜原件，不能只核人数。
3. 首次写入在 SQLite 的 BEGIN IMMEDIATE 后再查同一期。只有一个请求能提交。相同请求、审批人和内容可重放，换请求或预算则冲突。单条记录包含全部成绩与入围名单。报错先查 receipt(path, round_id)，核准请求号及内容再决定是否重试。若确认未写入但 Redis 已丢，须恢复原冻结版本后再核验，不能改用新一期。
4. 用独立连接按期查回执，无需 Redis。下方查询应只返回一行，payload 中 winners 含 111 人。

```sql
SELECT request, reviewer, payload FROM approval WHERE round_id = 'tenant7:dec:1';
```

在仓库根目录运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis`，依赖同上，Python 需 3.9+ 且带 sqlite3。也可用前面的 verify.py 命令。测试在退出前查回临时库并比对全部入围项。

2026-12-25，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4。两次回环联调均先拒绝少一席及落选者从 99 改为 98 的榜单，库内无决定。修复后两个请求同时竞争。删除 Redis 榜单后用已提交请求重试，换页大小也能重放。

```text
concurrent=1 approved, 1 conflict
partial_review=blocked changed_loser_score=blocked before=0
approved=111 cache_deleted=replay request_or_budget_change=blocked
```

前提是 Redis 键冻结不复用，审批时向审核人展示并绑定同一份可信原件。多页读取与 SQLite 提交之间没有跨库事务。一次完整比对需要容纳整榜。未测并发改榜、真实授权、跨主机容灾、资格下发或积分到账。

[SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [SQLite 示例](https://docs.python.org/3.13/library/sqlite3.html)

<a id="paged-publication"></a>
## 第 51 席写完进程就退出，111 人资格怎样继续发布？

[场景与选型](../../docs/scenarios/leaderboard-award-cutoff.md#paged-publication)。需要逐人查询获奖资格时，在上述独立审批成功后调用 [publish](approval.py)。只查看原决定可直接查 receipt。此处发布指把批准的席位写入同一 SQLite 库，后续发奖须另有到账流水。

1. 先执行 initialize(path) 建表，已有上节审批库也须执行一次。审批服务是唯一可信来源，禁止在外部改写决定。发布任务只传数据库路径、全局期次和原审批请求号。用 `publish(path, round_id, request)` 读取已批准的名单，不接受外部新名单，也不需要 Redis 在线。
2. BEGIN IMMEDIATE 串行处理同机写入。发布回执 publication 与全部 eligibility 行一次提交。每期席位唯一、会员唯一。席位表示名单次序，名次允许并列。写到一半退出时，重新打开库检查结果。遇到锁忙或响应丢失，用相同标识有限重试。
3. 重放逐项比对回执、席位、会员和名次。发现不一致时停止下游处理，保留原库并对照可信审批记录核查，不自动补行。若回执与全部资格同时丢失，无法区分从未发布和整库回档，不能依靠它防止外部重复发奖。

在仓库根目录执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis`，或用上方 verify.py 命令。依赖同审批步骤。[故障与竞争断言](verify.py)在临时库注入错误前逐行比对。项目接入时可在提交后用下列查询初查，期望一份名单共 111 行，其中 107 人并列第五。

```sql
SELECT count(*), sum(rank = 5) FROM eligibility WHERE round_id = 'tenant7:dec:1';
```

2026-12-25，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4。两次实测经 Redis 核榜、SQLite 审批后删除榜单。错期和错请求被拒。发布子进程写到第 51 席直接退出，重开后只剩审批。两个连接同时恢复，一次提交、一次重放。再把第 51 席名次改成第六，人数不变，重试被拒。

```text
exit73 after seat 51: approval=1 publication=0 eligibility=0
concurrent=published+replay seats=111 rank5=107 changed_rank=blocked
```

仅验本地进程中断和并发重试。未验断电、跨主机故障、审批原件篡改、旧库回档或钱包到账。

[外键](https://www.sqlite.org/foreignkeys.html) · [原子提交](https://www.sqlite.org/atomiccommit.html)

<a id="paged-points"></a>
## 111 人每人奖励 100 分，第 57 笔中断怎么办？

[场景与选型](../../docs/scenarios/leaderboard-award-cutoff.md#paged-points)。若单机积分活动可以接受整批串行写入，且资格库就是积分账本，可把整期奖励放在一个 SQLite 事务里。一个文件只能用于一个租户和一种积分账户体系。需要独立钱包时，另看[小榜按人续发](../../docs/scenarios/leaderboard-award-cutoff.md#points-wallet)，两条路径不能同时给同一期发分。

1. 用 [initialize](approval.py) 初始化专用库。审批人核准固定每人 100 分时，在上方 approve 调用中显式传 local_points=True，审批记录固定奖励规则 local-100-v1。budget 仍以人数计，111 人须准备 11100 分。默认只批资格，旧决定不能在重试时升级。
2. 若同库分数与审批可能一起回档，改用[独立原件核对](#award-archive)。仅信任本库时，Redis 核榜、SQLite 审批并完成 publish 后，调用 `pay(path, round_id, request)`。仅传期次与原审批请求号，不接受调用方改名单或传分值。事务内核对审批、发布回执及全部资格，写一份 payout 和逐人 credit。期次加会员、期次加席位分别唯一。earned 按会员汇总历期已获积分，不含消费扣减。
3. 锁忙或响应丢失时按原号有限重试。已有记录必须和名单逐项一致才返回 replay。若资格或流水不符，先停发核账，不自动覆盖。触发器拒绝普通 UPDATE 和 DELETE，不防管理员改库或整库回档。误发冲正需要独立审批与反向流水，本例未实现。

在仓库根运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis` 或上方 verify.py 命令。依赖与审批相同。[断言](verify.py)在退出清理前逐人核对。项目中可用以下查询检查本期人数、最低分、最高分与总分，示例结果为 111、100、100、11100。

```sql
SELECT count(*), min(points), max(points), sum(points)
FROM credit WHERE round_id='tenant7:dec:1';
```

2026-12-25 在 macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4 两次联调。资格已发布但未批积分时拒发。已批积分的另一份测试库在第 57 笔写完、提交前退出，重开时回执和流水都为零。两个连接重试只入账一次，111 人各得 100 分。删除流水被拒，资格名次改动后重放也被拒。

```text
eligibility_only=blocked exit74 after credit 57: payout=0 credits=0
paid+replay members=111 each=100 total=11100 delete=blocked rank_change=blocked
```

只验证本机合成数据的积分账本。未对接第三方钱包、真实审批、兑换消费或生产账户。

[SQLite 触发器](https://www.sqlite.org/lang_createtrigger.html) · [SQLite 汇总](https://www.sqlite.org/lang_aggfunc.html)

<a id="recheck-ties"></a>
## 同分会员漏发，审批和资格表却完全一致

只适用于每人固定 100 分、同分全部入围的本地账本。Redis 在审批时用于[核对排序](https://redis.io/docs/latest/commands/zrange/)，SQLite 保存全榜分数与决策。删榜后仍可按原期次和请求号调用 [publish 和 pay](approval.py)。两者在[写事务](https://www.sqlite.org/lang_transaction.html)内复用 standings，从保存的分数重新计算第 N 项分界及并列名次，逐人核对名单和名次类型，再检查资格及已有流水。代价是每次在锁内对全榜排序，适合小型活动。

按本页运行命令执行 [verify.py](verify.py)。2026-12-30，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4，独立回环实例联调两次。前四人各占一名，107 人并列第五。移除最后一名后旧版可发布；单独让审批、发布及资格同时缺这人，旧版也可入账。修复后两处都拒绝，布尔值冒充第一名也被拒绝。

```text
missing tied member: publish blocked, matching 110 rows blocked, credits=0
paid+replay members=111 each=100 total=11100 delete=blocked rank_change=blocked
```

测试用原快照撤销人为故障，重试确认 111 人各一笔。实际遇到差异先停发，独立复核分数、规则和流水，再按原号恢复；已经误发的转人工对账，不能删流水重发。未验原分数和规则同时回档、外部钱包及冲正。返回[排行榜奖励](../../docs/scenarios/leaderboard-award-cutoff.md#recheck-ties)。

<a id="award-archive"></a>
## 分数和名单同时回档，本地复算仍然通过

适用于全员参评、同分都发、每人 100 分的本地活动。独立保存的审批原件必须可信且与当前期次绑定。Redis 删榜后不再回源。由服务端读取审批文件，调用 [pay_from_archive(path, round_id, request, archive)](approval.py)，archive 为原始字节。限制该流程只能走此入口，旧 pay 没有外部比对。

1. 按[示例](verify.py)从独立封榜记录和确认的审批输入生成数组 `["award-v1", round_id, request, reviewer, decision]`。decision 包括 policy、key、seats、budget、scores、winners、reward。用 Python `json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode()` 序列化。格式不同也拒绝。不要从待修库重新导出作证明。
2. 在 [SQLite 写事务](https://www.sqlite.org/lang_transaction.html)中先复算，再核对原件，最后核对资格、发放回执与明细。差异转人工复核，确认流水后按原请求号重试。不要删除已有发放记录。
3. 从仓库根执行本页运行命令。2026-12-30，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4，两次本机联调。将最后一名并列会员从 100 分改为 98 分，审批、发布及资格同步减一。仅信任本库的副本发了 110 人，核对文件的库无回执、无流水。

```text
coherent rollback: local-only=110 archived=blocked credits=0
archived recovery: 111 paid once, wrong round replay blocked
```

还原测试数据后，缺原件、审核人错误均拒绝。第 57 笔后进程退出，两个连接重试只入账一次，共 11100 分。跨期重放被拒。文件来自合成数据，与库同机，未验证审批来源、异地保管、两端一起回档或外部冲正。返回[排行榜奖励](../../docs/scenarios/leaderboard-award-cutoff.md#award-archive)。
