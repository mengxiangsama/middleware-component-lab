# Valkey Sorted Set 按业务规则处理仓库排行榜并列

若奖励按前三个不同分数发放，先看[按分值分档](#score-tiers)。仅查名次可直接看下面的例子。需要结榜时核对预算和保存唯一名单，见[入围资格确认](#award-confirmation)。有独立资格名册时，先看[核对两份明细再选席位](../redis-award-eligibility-intersection/README.md#filtered-release)。逐人发积分可按[全榜审批](#points-wallet)或[先筛资格再发分](#filtered-wallet)选择接入方式。固定席位按[先达到最终积分](#first-to-score)裁决时需要权威计分顺序。

## 这个组件在项目中解决什么问题

仓库按处理完成积分排名。Valkey 有序集合的分数相同时，名次按成员字符串的字典序决定；如果产品规则要求数字 ID 排序，或者第 K 名有多少同分成员就全部显示，直接取排行榜前 K 条不一定正确。

Valkey 负责找分数边界，Python 负责按定义的业务顺序展示。示例分别核对严格 K 名和包含末位并列两种规则，不把观点当作计分规则。

## 怎么使用

1. 准备 Valkey 8.1.12 的 `valkey-server` 和 `valkey-cli`，以及 Python 3.9+。使用有序集合保存「仓库或参赛者 ID → 分数」。按业务先决定是否包含并列；本例明确选择同分时数字 ID 降序，分数用不超过精确整数范围的整数。
2. 用 [cutoff.lua](cutoff.lua) 的 `EVAL_RO` 在同次执行读第 K 名的分数，再选出所有不低于该分数的成员。少于 K 条时返回全量。避免两次独立请求间数据变化后形成混合结果。
3. 应用将成员 ID 按数字比较（保留原始 ID 的字符串形式），本例 Python 按分数和数字 ID 降序排列，然后按产品要求截取，或全部展示并列。若并列人很多，读脚本仍需限制榜单规模；不要在大榜单上无界拉取。

```sh
python3 -B labs/valkey-warehouse-leaderboard-ties/verify.py \
  /path/to/valkey-server /path/to/valkey-cli
```

## 怎么核对结果

Debian 13 x86_64 云电脑、GCC 14.2.0、Python 3.12.16、Valkey 8.1.12。 [验收](verify.py) 启动并仅连接本机临时 TCP 实例，核对该进程身份后才写实验榜单。使用官方 tag 从源码运行 `make -j3 MALLOC=libc BUILD_TLS=no OPT=-O2 valkey-server valkey-cli` 构建。

| 输入 | 实测 |
| --- | --- |
| ID 1 得 100 分；9、10、11 得 90 分；12 得 80 分 | 默认倒序前 2 为 1、9 |
| 同一榜单按业务数字顺序只取 2 | 1、11 |
| 第 2 名同分全部展示 | 1、11、10、9 |
| 不满 K 或榜单为空 | 分别返回全量或空列表 |

未验证生产排名政策、大规模并列或 Redis 托管兼容性。若单位不是整数，需另行约定分数精度和同分比较。

- [Valkey ZRANGE 官方手册](https://valkey.io/commands/zrange/) · [EVAL_RO](https://valkey.io/commands/eval_ro/) · [Valkey 8.1.12 源码](https://github.com/valkey-io/valkey/tree/8.1.12)

<a id="award-confirmation"></a>

## 运营确认结榜名单时，怎样避免漏掉并列和重复生成资格？

**解决什么业务问题？** 两次读分界期间有人加分，可能把已经落榜的人一起选进来。另一个风险是运营确认时没收到响应，重试又按新榜或新规则生成一批名单。

**建议怎么使用？** 只展示可沿用上面的查询。需要持久化资格时，由服务端保存批准的完整候选和规则，确认接口按同一活动期次返回唯一回执。先看[固定席位和并列入围的取舍](../../docs/scenarios/leaderboard-award-cutoff.md)。已有 Redis 或 Valkey 任选一个，SQLite 在本机负责确认事务。

### 最小接入

- **结榜服务**提供已核齐、只读且版本不复用的榜单。用正整数租户、活动、期次和版本构造键，分数为非负整数，写入前就应限制到 `2^53 - 1`。有序集合的双精度分数可能先丢失原值。会员号用无前导零的正十进制字符串，最大 `2^64 - 1`，比较时转 Python 整数，入库保留文本。字符串编码或小数积分需另定规则。
- **预览接口**调用 [preview](award.py)。`expected` 来自独立的闭榜记录，不能临时读取当前集合大小充当应到人数。[cutoff.lua](cutoff.lua) 在同一次 `EVAL_RO` 中核对人数。先找第 K 项，再用 `ZCOUNT` 计入完整分界组，超过 100 人拒绝在线确认。非空榜不足 K 就全取，缺键不能区分空榜与丢失，交人工核查。只读脚本保证本次读取一致，不能冻结后续写入。
- **确认接口**从可信服务取回原 `Approval`，不能采信客户端自报的名单或预算。示例用合成的已闭榜数据和内存中的批准对象。首次提交复核全体候选，固定席位也包含分界处未获席者。应到人数相等不证明榜单正确，分界以下的等量换人、首次预览前已被替换的成员和复核后的榜单变动仍要靠上游保证。
- **名单库**只在初始化时调用一次 `initialize(path)`。同一租户、活动、期次只允许一份决议，版本和规则保存在回执中。先查回执，再在数据库事务外复核榜单，最后 `BEGIN IMMEDIATE` 取写锁后再查一次。表头和资格一起提交，每人一行，每个席位一行。固定席位只取前 K，比赛名次按严格更高分人数加一，允许出现 1、1、3、3。

[可运行调用](verify_award.py)中的 `cmd` 是指向独立实例的命令函数。以下调用假设已写入 `closed:7:21:1:v3`，名单库已经初始化。真实系统须保留原批准对象供任务恢复。

```python
rule = Rule(tenant=7, activity=21, period=1, version=3,
            expected=7, k=5, mode="ties", budget=6)
approved = preview(cmd, rule)
release_id, rows = confirm(path, cmd, approved)
```

每人消耗一个名额。若退款、取消或重新计分会影响已确定的资格，应走独立的审批和补偿流程。不能通过换版本号绕开本期唯一约束。出现 `SQLITE_BUSY` 或进程中断，先按同一请求查回执，无记录才在限次退避后重新确认。缺榜要恢复原冻结版。已提交但资格行与回执不符时停止发放并对账。外部发奖可用租户、活动、期次和会员构造稳定业务键，示例未连接外部发奖系统。

### 复现与核对

仓库根目录运行[验证脚本](verify.sh)。需要 Python 3.11+ 含 sqlite3、curl、tar、make 和 C 编译工具链。脚本下载并校验源码，在临时目录内构建，使用回环随机端口并核对进程号，先跑原例再联调。也可在引擎名后传对应版本的服务端和命令行程序路径，跳过下载和编译。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey
```

样例从空库开始。31、22、20、18 分别得 150、140、130、120 分。9 和 10 都是 100 分，1 得 90 分。租户 7 并列入围，租户 8 独立验证固定五席。在临时库清理前可执行以下 SQL，脚本直接断言对应行。最后两条并列资格应为席位 5 的 10 和席位 6 的 9，比赛名次均为 5。

```sql
SELECT r.tenant, e.seat, e.member, e.score, e.competition_rank
FROM release AS r JOIN eligibility AS e ON e.release_id = r.id
WHERE r.activity = 21 AND r.period = 1
ORDER BY r.tenant, e.seat;
```

2026-12-18，macOS 26.5 arm64、Apple clang 21、CPython 3.13.7、SQLite 3.50.4。Redis 7.4.12 和 Valkey 8.1.12 分别配合 SQLite 运行，独立编译与复用二进制两种方式结果一致。两个独立写连接在复核后同时竞争。另启动子进程，分别在第一条资格写完和提交完成后直接退出，再重开文件。以下为两套联调各自得到的相同断言输出。

```text
PASS score changed between reads: old boundary 90 selected 4, EVAL_RO selected 2
PASS 6/7 participants blocked even with all winners present
PASS raw seat 5 = 9, numeric seat 5 = 10; changed tie group and 5-seat budget blocked
PASS exit after first row: 0/0; after commit: 1/6; replay without board, changed request refused
PASS missing source and SQLITE_BUSY: no writes; retry for other tenant saved 5
PASS concurrent same request: one receipt; conflicting rules: one winner
PASS same-size receipt corruption refused; restored original receipt
PASS ties 100 accepted, 101 blocked; invalid IDs and scores rejected; short board kept UInt64 ID
PASS SQLite 3.50.4, integrity ok, temporary ledger removed
```

覆盖单机合成榜和本地文件库。此确认步骤依赖外部封榜与审批，未测鉴权、实际发放、集群切换、离线大榜或掉电。需要本地保存封榜与审批时，见[从流水恢复名单](#durable-closure)。候选上限是本例选择，读脚本执行期间会阻塞其他命令，生产阈值需结合成员长度、延迟与资源评估。

官方资料包括 [Redis ZRANGE](https://redis.io/docs/latest/commands/zrange/)、[EVAL_RO](https://redis.io/docs/latest/commands/eval_ro/)、[分数精度](https://redis.io/docs/latest/commands/zadd/)、[Valkey ZCOUNT](https://valkey.io/commands/zcount/)、[脚本原子性](https://valkey.io/topics/programmability/)、[SQLite 事务](https://www.sqlite.org/lang_transaction.html)和[原子提交](https://www.sqlite.org/atomiccommit.html)。

<a id="durable-closure"></a>
## 审批后进程退出，缓存也丢了，怎样恢复原来的获奖名单？

**解决什么业务问题？** 运营已核对并列第五的两个人，资格还没写完，服务重启了。此时重算实时榜可能纳入迟到的分数。任务需要证明它使用的是哪一期、哪条流水截止、谁批准的哪一份名单，还要防止重复发放资格。

**建议怎么使用？** 若已有可信的封榜和审批服务，沿用[资格确认](#award-confirmation)，由它们提供稳定输入。小活动缺这些记录时，用 SQLite 串行写入计分、封榜和审批，已有 Redis 或 Valkey 任选一个作为可重建的有序集合。SQLite 单独排序也能满足小榜查询，这里增加缓存是为了复用现有预览与确认接口。纯展示无需审批链路。

### 接入顺序

在独立空库调用一次 [setup](settlement.py)，安装资格表、计分表和审批门禁。接入方传入受信租户、活动、期次，三者组成 `scope`。不要在旧的仅确认库上直接启用。缓存使用独立版本键，同一键只服务这一份冻结记录。

1. **积分接收。** 在 `with write(path) as db` 内调用 `score(db, scope, seq, member, points)`。每期一个从 1 开始的连续序号空间，可乱序到达。每个序号对应一次正整数加分，完全一致的重投返回 `replay`，不累加，换人或改分拒绝。会员号以十进制文本保留无符号大整数。
2. **结榜。** 在同样的写事务中调用 `seal(db, rule, through)`。上游给出独立的最终序号和应到人数。确认序号恰好为 1 到终点、人数吻合、总分小于 2 的 53 次方，再保存完整分数、版本、名额、规则及预算。缺号时补齐真实流水，越界或冲突时先查来源。落分先提交则进入核对，封榜先提交则拒绝新流水，重投原事件仍可识别。换版不能重封同一期。
3. **运营复核。** `prepare(path, cmd, scope)` 用一段 Lua 在缺榜时一次建榜，已有榜则逐人逐分比较。发现差异立即停止，不能直接覆盖。正常时用 [cutoff.lua](cutoff.lua) 取全分界组，再与 SQLite 冻结结果比较。即使两次脚本间发生换榜，也不能用改变后的入围者替换审批内容。排查并隔离坏缓存后才能按原记录恢复。
4. **持久审批。** 审批接口拿到用户实际复核的提案后调用 `approve(path, reviewed, request, reviewer)`。核对完整候选、规则和预算，记录审核者与请求号。每期只接受一份决议，请求号在租户内唯一。相同请求、审核者和内容可以重试，冲突停止。六人同获资格但预算仅五份时不会留下审批，需另行裁决，示例不自动放宽预算或改规则。 使用旧库或批量导入时先读[审批号冲突与升级前核对](#history-guard)。
5. **发布资格。** 队列只需携带期次标识和原审批请求号。调用 `publish(path, cmd, scope, request)`，从 SQLite 重建决议，无审批时拒绝。缓存缺失时先按冻结版恢复，再复用 [confirm](award.py) 写资格。提交后即使无缓存也能按原请求查回执。出现 `SQLITE_BUSY` 或响应不明时按原键限次退避重试。下游逐人幂等和对账参见[独立积分库](#points-wallet)。

应用内最小调用顺序如下。这里假定 `path` 是已经完成初始化的数据库，`cmd` 是返回解码结果的命令接口，实验使用 [query](verify.py) 绑定临时客户端和端口。线上要把审批和发布分到各自的授权入口。

```python
from award import Rule
from settlement import approve, prepare, publish, score, seal, write

rule = Rule(7, 21, 1, 3, 7, 5, "ties", 6)
events = [(31, 150), (22, 140), (20, 130), (18, 120), (9, 100), (10, 90), (1, 90), (10, 10)]
for seq, (member, points) in enumerate(events, 1):
    with write(path) as db:
        score(db, rule.scope, seq, member, points)
with write(path) as db:
    seal(db, rule, through=8)
reviewed = prepare(path, cmd, rule.scope)
# After the operator accepts this exact proposal:
approve(path, reviewed, "review7", "ops1")
release_id, rows = publish(path, cmd, rule.scope, "review7")
```

### 复现与核对

在仓库根运行下面任一命令，依赖同[原实验](#award-confirmation)。[验证脚本](verify.sh)连跑原榜单、原资格确认和[封榜恢复用例](verify_settlement.py)。每次只连接独立回环服务，退出后清除临时库。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey
```

空库起步，第一期 7 人、8 条流水。会员 10 两次加分 90 和 10，与会员 9 同为 100 分。把第 6 条换成第 9 条，人数、条数、分数都不变，仍须拒绝封榜。补齐后按以下五项读输出中的计数，依次是流水、封榜、审批、发布、资格。封榜与审批后分别退出并重开文件，缓存建好后也单独退出。写完首行强停不留半份名单，提交后强停则能找回同一批六人。第二期固定五席，两条审批同时竞争，只接受一份。

在 `verify` 结束前对主实验库执行以下查询。脚本直接断言两期分别为 6 人含 2 个第五名、5 人含 1 个第五名。预算和规模反例使用另一份临时库。

```sql
SELECT s.period, s.through_seq, d.reviewer, COUNT(*) AS recipients,
       SUM(e.competition_rank = 5) AS fifths
FROM sealed s JOIN decision d USING (tenant, activity, period)
JOIN release r USING (tenant, activity, period)
JOIN eligibility e ON e.release_id = r.id
WHERE s.tenant = 7 AND s.activity = 21
GROUP BY s.period, s.through_seq, d.reviewer ORDER BY s.period;
```

2026-12-18，macOS 26.5 arm64、Apple clang 21、Python 3.13.7、SQLite 3.50.4。Redis 7.4.12 和 Valkey 8.1.12 分别与 SQLite 在本机联调。重新下载编译与指定二进制两种方式得到以下相同输出。

```text
PASS gap, swapped seq 6/9, extra and population blocked; score/close writers busy; rollback then restart 8/1/0/0/0
PASS exact retry accepted; altered event, late score and new closure refused
PASS no approval, changed rule, trimmed ties and wrong request blocked; approval exit 8/1/1/0/0
PASS tail swap and cutoff race refused; missing cache rebuilt; first row exit 0/0, commit exit 1/6
PASS replay without cache: 31 22 20 18 10 9; ranks 1 2 3 4 5 5
PASS competing approvals: one winner, other period fixed 5; totals 16/2/2/2/11
PASS 6 winners on budget 5: no decision; 101 participants and score overflow rejected
PASS period / final sequence / reviewer / recipients / fifths [(1, 8, 'ops1', 6, 2), (2, 8, 'ops2', 5, 1)]
PASS integrity ok, temporary settlement removed
```

**适用边界。** 本例每期限 1000 条流水、100 名参与者，限制的是整榜人数。只核对候选的原方案限制 100 名入围候选。SQLite 单写者会串行，Lua 检查整榜时也会占用引擎。示例假定写入口受控，审批身份、独立截止消息和计分输入均为合成数据，不能识别上游把流水及截止序号一起漏报。未验证外部审批鉴权、重开结榜、扣分、实际发奖、数据库回档、集群或断电。

[SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [触发器](https://www.sqlite.org/lang_createtrigger.html) · [Redis 有序集合精度](https://redis.io/docs/latest/commands/zadd/) · [Valkey 计分](https://valkey.io/commands/zadd/) · [官方 Redis 测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/zset.tcl) · [官方 Valkey 测试](https://github.com/valkey-io/valkey/blob/8.1.12/tests/unit/type/zset.tcl)

<a id="first-to-score"></a>

## 第五名同分，怎样把奖励发给最先达到最终积分的人？

**解决什么业务问题？** 前四人依次得 150、140、130、120 分。剩下三人同为 100 分，只剩一个名额。活动事先公布同分先达者优先。9 最早参赛，但只拿到 20 分，后来才补齐。消息倒序投递时也要把第五席给 8。

| 权威流水号 | 会员 | 本次加分 | 累计 |
| --- | --- | --- | --- |
| 5 | 9 | 20 | 20 |
| 6 | 8 | 100 | 100 |
| 7 | 10 | 100 | 100 |
| 8 | 9 | 80 | 100 |

**建议怎么使用？** 只适用于全员参评、每次严格加正整数分、有全期唯一且代表业务先后的连续序号的活动。每人最后一次加分正好是首次达到其最终分数的时刻。先按总分降序，同分才按该序号升序。推荐保留全组一起核对。若承诺并列全发或按数字编号决胜，沿用[原确认规则](#award-confirmation)。有扣分、撤销、并列时刻或跨分区无统一先后时，先明确裁决依据，不能直接套用最后一次加分。仅有 Redis 最终分数无法推回达分时刻。

### 接入和重试

1. 沿用[封榜服务](settlement.py)的 `setup`、`write` 和 `score`。每期不超过 100 人、1000 条正整数加分，个人累计小于 2 的 53 次方。以租户、活动、期次和序号识别重放，同号改值拒绝。计分服务独立给出截止序号和应到人数。真实业务必须事先固定政策，不能看到结果后选规则。
2. 在 `write(path)` 事务内，用 `seal_arrival(db, rule, through)` 替代普通的 `seal`。例如 `Rule(tenant=7, activity=41, period=1, version=3, expected=7, k=5, mode="fixed", budget=5)`，截止为 8。缺号、多号或人数不符先停。原来已封的普通榜不能改用先达分规则。
3. 运营预览调用 `prepare(path, cmd, rule.scope)`。Redis [只读脚本](cutoff.lua)取齐分界组，再由 [arrival.py](arrival.py) 根据 SQLite 封存的流水复算总分和达分序号。两边核对后才截固定席位。不要直接把 [award.preview](award.py) 的数字 ID 顺序交给运营。六席时 8 和 10 占第五、第六席，比赛名次同为第五。
4. 审核通过后调用 `approve(path, reviewed, request, reviewer)`。审批绑定规则、截止、候选及每人总分与达分序号。按原审批号 `publish(path, cmd, rule.scope, request)`，资格在同一 SQLite 事务中提交。未提交时缺榜可重建，同版本异分先隔离。已经提交时按原决定查回执。遇写锁忙先回退再查原号。
5. 需要逐人入账时接[积分任务](wallet.py)的 `pay_round`，连接和余额前提沿用[全榜钱包](#points-wallet)。PostgreSQL 保存审批号、决定摘要和奖励分值。不同名单不可接手原计划。每位入围者各有一笔 100 分的奖励流水与余额更新，和比赛得分分开。中断后按原号重查，流水与余额不符先人工核对。

### 复现与结果核对

从仓库根目录运行。第一条运行到资格，第二条包含资格并另起本机 PostgreSQL。依赖 Python 3.11 以上（含 SQLite）、POSIX shell、curl、tar、make 和 C 工具链。第二条另需非 root 用户、pip、unzip、支持 xz 的 tar 及[积分库运行条件](#points-wallet)。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet
```

本轮使用[脚本](verify.sh)的预置程序入口。下列环境变量分别指向 Redis 的两个可执行文件、内含 `bin/initdb` 和 `bin/postgres` 的 PostgreSQL 目录、装有 psycopg 的隔离目录。脚本只连接自建的回环实例。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis "$SERVER" "$CLI"
LAB_AWARD_PG="$PG_ROOT" LAB_AWARD_DRIVER="$DRIVER" \
  sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet "$SERVER" "$CLI"
```

2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8 和 psycopg 3.3.2 上联调。[资格断言](verify_arrival.py)连续三次一致，[发分断言](verify_wallet.py)使用租户 9 的独立样本。关键输出如下。

```text
CHECK gap/conflict/late/policy_change=blocked replay=once
CHECK raw=9 numeric=10 first=8 reached=8@6,10@7,9@8
CHECK same_scores_changed_winner=10 same_seats_changed_history=blocked
CHECK cache_conflict=blocked exit73=0/0 concurrent=1/5 replay_without_cache=1/5
CHECK seats [(1, '31', 150, 1), (2, '22', 140, 2), (3, '20', 130, 3), (4, '18', 120, 4), (5, '8', 100, 5)]
CHECK six_seats=8,10 ranks=5,5
CHECK arrival exit74=4/400 changed_fifth=blocked two_workers_added=1 replay=0
CHECK arrival balances [('10', 0), ('18', 100), ('20', 100), ('22', 100), ('31', 100), ('8', 100), ('9', 0)]
```

- SQLite 在写第一行资格时子进程退出 73，重开后发布和席位均为零。并发重试后是一份回执和五席。互换第 6、7 号的独立样本最终分数完全相同，却会选中 10。它不能替换原审批。
- PostgreSQL 在第四人到账后子进程退出 74，余额共 400 分。此时 Redis 已停。把另一份同号异名单送来被拒，两个任务按原名单只补一人，重跑新增零笔。下面的查询可在隔离实例清理前核对，第五条应为会员 8、席位 5、名次 5、奖励 100 分。

```sql
SELECT member, seat, competition_rank, points FROM prize_credit
WHERE tenant=9 AND activity=41 AND period=1 ORDER BY seat;
SELECT member, balance FROM prize_account WHERE tenant=9 ORDER BY member;
```

仅实测合成流水、审批和专用零余额积分账户。未验证权威序号本身是否真实、负向调整、先筛资格再按先达分排序、Valkey 的先达分路径、跨库同时回档或第三方发放。仅凭序号连续不能识别在入库前就被整体换序的来源。

参考 [Redis 同分顺序](https://redis.io/docs/latest/commands/zrange/)、[7.4.12 官方测试](https://raw.githubusercontent.com/redis/redis/7.4.12/tests/unit/type/zset.tcl)、[只读脚本](https://redis.io/docs/latest/commands/eval_ro/)、[SQLite 写事务](https://www.sqlite.org/lang_transaction.html)、[PostgreSQL 冲突处理](https://www.postgresql.org/docs/17/sql-insert.html)、[17.8 官方回归](https://raw.githubusercontent.com/postgres/postgres/REL_17_8/src/test/regress/sql/insert_conflict.sql)与[驱动事务](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)。

<a id="points-wallet"></a>
## 已发布的排行榜怎样逐人发积分，宕机后怎样补齐？

**适用问题。** 本节演示全榜参评。需要独立名册时转到[先筛资格再发分](#filtered-wallet)。每位入围会员统一加 100 奖励积分。比赛所得 150 分或 100 分只用于排名。并列第五都入围时要发 600 分，固定五席时只发 500 分。发到一半重启，任务进度和余额合计都无法单独证明谁已经收到。

**建议用在有独立积分库的小活动。** 从 [已发布资格](#durable-closure)读原名单，PostgreSQL 管理单独的奖励积分账户、发放计划和流水。允许每人分开提交。若资格和账户同库，先看[同库事务和其他选择](../../docs/scenarios/leaderboard-award-cutoff.md#points-wallet)。

### 运行和接入

从仓库根目录执行。需非 root、Python 3.11+（含 SQLite 和 pip）、curl、tar/xz、unzip、make、C 编译工具链及网络访问。不要指定线上实例。[脚本](verify.sh)校验 Redis 和 PostgreSQL 包摘要，安装私有目录内的驱动，创建独立的回环实例和空库。退出时移除测试目录。只跑原资格用例时省掉 `--wallet`。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet
```

1. 上游沿用 [settlement.py](settlement.py) 的 `publish`。发放端只读 SQLite 文件，在同一读事务中调用 `frozen` 和 [receipt](award.py)，核对原审批请求、候选和实际发布的逐人记录。只读原资格，不调用会新建资格的发布函数。
2. 在空测试库执行 [wallet.py](wallet.py) 的 `SCHEMA` 一次。由积分系统预先创建零余额的 `prize_account(tenant,member)`。会员号是规范十进制文本，避免有符号整数截断。发放端持有指向该独立库的空闲 psycopg 连接，设置 `autocommit=True`，每个人的 `transaction()` 才是独立提交。完整建库及调用在 [verify_wallet.py](verify_wallet.py) 的 `verify`。
3. 发布完成后调 `pay_round(path, db, (7, 21, 1), "review7")`。参数依次是本地资格库路径、上述连接、租户与活动及期次、原审批号。返回值是本次新入账人数和该期核对通过的总人数。多个执行者合计补 3 人，每个执行者返回的总人数都是 6。重跑返回 `(0, 6)`。第二期使用 `(7, 21, 2)` 与 `review8`。

### 事务和异常处置

- `prize_round` 以租户、活动、期次固定请求号、批准内容和发放分值。相同期次不能通过更换请求号或规则重新发一遍。核对前后各使用一次可重复读快照，逐人比对本期流水，另对本租户所有期做余额核对。只补查明的缺项。
- `prize_credit` 同一期每人、每席各有唯一约束。插入用 `ON CONFLICT DO NOTHING RETURNING` 同时处理两种冲突。只有插入成功才加余额，账户缺失会回滚流水。未插入时使用读已提交下的下一条查询核对本人席位、名次和分值，不能把另一个人的同席流水当成成功。
- 事务中断会撤销该人的修改，前面已提交的人保留。连接异常、结果未知或锁超时，换用空闲连接，原参数限次退避重查。审核号变化、错人占位、专户余额和流水不符时暂停，保存凭证并核实。测试中的直接改表用于注入异常，线上冲正需另经授权并留痕。

### 查账和实测结果

脚本在清理前运行以下两条查询并逐项断言。积分账户从 0 开始，第一期的第 3 笔提交后子进程立即退出，此时只有 31、22、20 三名会员各 100。两条连接竞争第 4 笔时，观察连接通过 `pg_blocking_pids` 确认锁等待。两人同为第五的第一期恢复到 6 笔，固定五席的第二期在最后一笔提交后退出。重试后 9 号只有第一期的 100 分，10 号两期共 200 分。

```sql
SELECT period, count(*), sum(points),
       array_agg(member ORDER BY seat) AS recipients
FROM prize_credit WHERE tenant=7 AND activity=21
GROUP BY period ORDER BY period;

SELECT member, balance FROM prize_account
WHERE tenant=7 ORDER BY member;
```

2026-12-18，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、Redis 7.4.12、PostgreSQL 17.8（Zonky 17.8.0）、psycopg 3.3.2。脚本重新构建与指定已校验的本机程序，两次下列结果一致。

```text
PASS unpublished, wrong approval, changed eligibility, boolean period and nested transaction blocked
PASS missing account and two pre-commit exits: 0; after third commit: 3 credits / 300
PASS same count and total but wrong recipient, wrong points, lost ledger and plan drift blocked
PASS unexpected member took seat 4 after audit; stopped without crediting member 18
PASS observed PostgreSQL lock wait; two workers added 3, replay added 0
PASS fixed five: exit after final commit, restart added 0
PASS credits [(1, 6, 600, ['31', '22', '20', '18', '10', '9']), (2, 5, 500, ['31', '22', '20', '18', '10'])]
PASS balances [('10', 200), ('18', 200), ('20', 200), ('22', 200), ('31', 200), ('9', 100)]
PASS PostgreSQL 17.8 stopped, psycopg 3.3.2
```

**限制。** 本实验的积分库只允许发放程序写入，账户从零开始且不消费，无并行的手工改账。演示覆盖三种进程退出时点、两条独立连接、同人数同总分换人及缺流水。检测出冲突只会停止后续发放，已提交的个人入账不会整体回滚。每期最多 100 名参与者，核账要扫描租户历史，不能直接套用到大账本。若余额和流水同时丢失，必须另取独立凭据。未测试网络丢失 COMMIT 回包、数据库宕机、现金发奖、第三方钱包、跨机部署或 Valkey 发放。

[PostgreSQL 冲突处理](https://www.postgresql.org/docs/17/sql-insert.html) · [事务隔离](https://www.postgresql.org/docs/17/transaction-iso.html) · [17.8 冲突回归示例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/insert_conflict.sql) · [psycopg 事务与保存点](https://www.psycopg.org/psycopg3/docs/basic/transactions.html) · [SQLite 读事务](https://www.sqlite.org/lang_transaction.html)

<a id="filtered-wallet"></a>

## 先筛参赛资格，再发积分。缓存没了，如何接着发？

**解决什么业务问题？** 会员 55 得 150 分却没有参赛资格。名册里 10 和 9 都得 100 分，并列第一，11 只有 99 分。活动规定至少 100 分才能参加排名，第一名并列都发，每人固定奖励 100 积分。10 刚到账，任务就退出。恢复后应只补 9，不能给 55 或 11 入账，也不能重复发给 10。

**建议怎么使用？** 有独立资格名单、可以核对最后一笔计分序号的小活动，在 SQLite 封榜时同时保存名册和门槛。发布前让 Redis 核对两份明细，发分时只读已发布的资格及原审批，再核查 PostgreSQL 流水。只有预览需求时可停在[交集与席位确认](../redis-award-eligibility-intersection/README.md#filtered-release)。全员都可参评的活动继续用[全榜流程](#points-wallet)。

### 从封榜到入账

1. **新活动建库。** 用 [settlement.setup](settlement.py) 初始化空的 SQLite 资格库。计分服务在 `write(path)` 事务里用 `score` 接收同一期连续编号的正整数加分流水。最多 1000 条、100 名得分者。独立名册也至多 100 人，业务方需核对来源、版本及完整性。仅有 `award.initialize` 创建的表头和席位无法证明谁批准了原名册，不要据此追补审批。
2. **确定谁能参评。** 在同一写事务里调用 `seal_filtered(source, rule, through, minimum, eligible)`。第一期用租户 8、活动 21、期次 1、版本 3、5 人成绩、截止序号 5、门槛 100、资格 `("9","10","11")`、前 1 名含并列、预算 2 席。缺名单要停，明确的空名单可以封存。封存后再改门槛、名册或切回全榜都被拒绝。
3. **审批并发布。** `prepare(path, cmd, scope)` 用[冻结明细和 Redis 核对](filtered.py)得出候选，审批端复核后用 `approve` 保存原审批号与审核人。任务用 `publish(path, cmd, scope, request)` 发布本期唯一席位。Redis 三个版本键全丢时，按封存原件重建再核对。部分丢失或同人数换人时保留现场，先核实并修复副本，禁止把不一致的版本当作缓存未命中。示例删键仅为隔离环境注入故障。
4. **按人入账。** 按[积分库准备方法](#points-wallet)在空 PostgreSQL 库创建专用账户和流水表。任务调用 [pay_round](wallet.py)，第一期参数为 `path, db, (8, 21, 1), "members-1"`。在 SQLite 同一只读快照里从封存明细推导获奖者，逐条对照原审批和已发布席位。此时不需要 Redis。PostgreSQL 对这一期保存审批号、完整批准内容的 SHA-256 摘要和固定分值，无需复制全部未获奖会员。摘要用于识别计划变化，审核人身份及权限由上游负责。
5. **中断恢复。** 沿用同一期和审批号重试。每个人的流水和余额一起提交。两个任务都查到 9 未领时，唯一约束只允许一次新增，另一方核对已有流水。不同门槛即使选出同两人，也不能替换已开始发放的计划。已入账部分不会自动撤回，错人、错账或冲正需冻结后续处理并另行核实。

### 复现与查账

从仓库根运行下列命令。需要非 root 用户、Python 3.11 及以上（带 SQLite、pip）、编译工具、make、curl、unzip 和支持 xz 的 tar。脚本先回归全榜，再执行[过滤名单联调](verify_wallet.py)中的 `filtered_payout`，自动创建并清理临时实例。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet
```

2026-12-20，macOS 26.5 arm64、Apple clang 21、CPython 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8（Zonky 17.8.0）、psycopg 3.3.2。源码构建和复用独立二进制均通过。重点核对以下输出。

```text
PASS filtered: unpublished, swapped and partial rosters blocked; full cache loss rebuilt 10,9
PASS filtered: exit after 10 credited; wrong request, changed threshold and wrong recipient blocked
PASS filtered: two workers added 1, replay added 0, empty approved roster paid 0
PASS filtered balances [('10', 100), ('11', 0), ('55', 0), ('9', 100)]
```

测试在清理前用以下查询核对。第一期已审批但未发布时不生成发放计划。发布后停止 Redis，发放子进程在 10 的事务提交后退出，此时仅一条流水。改错席位的试验被拦截，修复后两个独立连接并发续发。最终仅有 `10 / 1 / 1 / 100`、`9 / 2 / 1 / 100`。第二期明确空名册，保留空计划，新增 0 笔。

```sql
SELECT member,seat,competition_rank,points FROM prize_credit
WHERE tenant=8 ORDER BY period,seat;
SELECT member,balance FROM prize_account WHERE tenant=8 ORDER BY member;
```

本轮只用合成名册和零起始、只进不出的独立奖励账户。未验证外部审批、历史表迁移、Valkey 过滤发分、跨机宕机、两库同时回档或第三方积分冲正。SQLite 写入串行，发分仍需核对本租户历史流水。可参考 [Redis 脚本原子执行](https://redis.io/docs/latest/develop/programmability/eval-intro/)、[SQLite 事务](https://www.sqlite.org/lang_transaction.html)和 [PostgreSQL 冲突处理](https://www.postgresql.org/docs/17/sql-insert.html)。

<a id="history-guard"></a>

## 重导排行榜审批后，为什么两期只剩一条审批？

**解决什么业务问题？** 第一期的审批号是 `review7`，第二期是 `review8`。补录脚本误把第一期内容和第二期请求号拼在一起。SQLite 的替换写入可能先移除两个唯一键各自对应的旧行，再插入一条新行。榜单分数没动，但两个原请求都无法按原期次发布。

**建议怎么使用？** 重试走[计分、封榜和审批接口](settlement.py)，不要用整行替换重放。已有完整审批库先停写、核查副本和独立审批记录，再安装保护。只有唯一席位回执、没有原审批的库不能靠补建触发器恢复审核依据。若只有展示需求，仍用上面的有序集合查询。

### 冲突在哪里被拦住

[旧版实现](https://github.com/mengxiangsama/middleware-component-lab/blob/cecc775ece886234286223ff625251599c6b43c1/labs/valkey-warehouse-leaderboard-ties/settlement.py)的服务接口会先查重放。问题出在直接写表的同步程序。显式 UPDATE 和 DELETE 有保护，但在写连接的 `recursive_triggers=OFF` 时，SQLite 对 `REPLACE` 冲突行的隐式删除不触发删除保护。仅在某个连接打开该开关不能约束其他导入连接。

新库用 `setup(path)` 初始化一次。原有保护继续生效，三个 `BEFORE INSERT` 触发器在发生替换前拒绝已存在的业务键。

| 表 | 已有记录如何识别 | 同一业务操作重试 |
| --- | --- | --- |
| score_event | 租户、活动、期次、流水序号 | `score` 核对会员与分值 |
| sealed | 租户、活动、期次 | `seal` 或 `seal_filtered` 核对规则及截止序号 |
| decision | 同一期次，或同租户已用过的审批请求号 | `approve` 核对期次、请求号、审核者和完整内容 |

同租户跨期不能借号，不同租户可以使用相同请求号。业务接口允许完全相同的重放，直接重插相同主键仍会被拦。用 `with write(path) as db` 包住整批计分，让异常离开事务后再隔离错批。触发器的 `RAISE(ABORT,...)` 只撤销当前语句，在事务内吞掉异常可能提交前面的写入。校验失败须查原依据，不能自动换号。

### 旧库怎样恢复处理

1. 暂停写入、发布和发分，保留原文件和已提交的日志，在一致的离线副本上操作。独立核对计分流水、冻结榜、已发布资格和积分账。若名册或决议已丢失，先从可信归档复原，不能从当前排名猜回原审批。
2. 从独立审批归档按 `tenant, activity, period` 升序提供全库每一份审批。每行六个字段，前三项为整数，其余为字符串。最后一项是运营实际批准时保存的 `reviewed.payload()` 原文，须逐字相同。不要从待核对的 decision 表生成归档。示例中用合成审批输入留存的副本。
3. 在示例目录调用[离线升级](upgrade_guards.py)。需要 SQLite 本机文件的读写权限。只接受本示例原结构或已完整升级的结构，表或触发器定义有差异就停止。取不到写锁时先结束其他写入，确认副本正确再限次重试。

```python
from upgrade_guards import install

# archived_rows 每行是 (tenant, activity, period, request, reviewer, approved)
status = install(offline_copy, archive=archived_rows)
# 首次 installed，原样重试 already protected
```

升级用 `mode=rw` 打开已有文件，取得 `BEGIN IMMEDIATE` 写锁，做结构、完整性和外键检查，逐行对照独立审批后在同一事务内加入三个触发器。它不修复旧数据，也不核验归档来源。以下查询可在副本上复核两期的审批与发布人数，尚未发布时人数为 0。

```sql
SELECT d.period, d.request, d.reviewer, r.id, count(e.member) AS seats
FROM decision d LEFT JOIN release r USING (tenant, activity, period)
LEFT JOIN eligibility e ON e.release_id = r.id
WHERE d.tenant = 7 AND d.activity = 21 AND d.period IN (1, 2)
GROUP BY d.period, d.request, d.reviewer, r.id ORDER BY d.period;
```

确认无误后，按原号调用 `publish`。只有缓存缺失才按[冻结榜重建](#durable-closure)。已发一部分的任务用[逐人积分账](#points-wallet)对账续发。新版本的结榜写事务、冻结记录读取和积分任务遇到缺失或不匹配的三条新保护会停止，旧进程和外部写入方须一并管控。保护范围不含任意新增伪造记录、表结构修改、整库回退、真实审批权限或已发积分冲正。

### 复现和证据

在仓库根运行。前两条任选其一，第三条另验发分中断后续发。需要 Python 3.11+ 含 sqlite3、curl、tar、make、C 编译器和联网下载。钱包路径另需非 root、pip、unzip、tar/xz，支持平台见[运行脚本](verify.sh)。全部使用临时数据库和回环服务。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet
```

2026-12-22，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4，Redis 7.4.12 与 Valkey 8.1.12 分别联调。改动前用旧代码复现两份决议被替换成一份，原号均失效，第一期用错号仍能发布六席。[回归用例](verify_history.py)在独立测试库复现旧结构，完整性和外键检查均通过，但独立审批核对失败，新发布入口也拒绝处理。新库和正常升级库分别验证错批整体回滚、跨期撞号、删除缓存后的原号重放。另验升级时写锁竞争。另以旧提交直接生成一期已发布、一期待发布的副本，升级后保持原回执，合计两份表头、11 席。

[钱包测试](verify_wallet.py)另用 Redis、PostgreSQL 17.8 和 psycopg 3.3.2。第三笔积分提交后退出，旧结构暂停续发，核对升级后拦住跨期写入。原 300 分保持不变，两个任务只补三人，第一期最终 600 分，第二期 500 分。没有连接第三方钱包。核对退出码 0 和以下输出节选。

```text
PASS damaged legacy copy: archive mismatch, no guards installed
CONTROL decisions 2 -> 1 despite integrity ok; guarded publisher refused misbound review8
PASS cache loss: review7 -> 6, review8 -> 5; deleted-cache replay still 2 releases / 11 seats
PASS old schema paused, upgrade and cross-period conflict check left 3 credits / 300 unchanged
PASS observed PostgreSQL lock wait; two workers added 3, replay added 0
```

官方参考：[SQLite 冲突处理](https://www.sqlite.org/lang_conflict.html) · [触发器与 RAISE](https://www.sqlite.org/lang_createtrigger.html) · [SQLite 3.50.4 官方触发器测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/triggerC.test) · [PostgreSQL 冲突处理与 RETURNING](https://www.postgresql.org/docs/17/sql-insert.html)。

<a id="exact-posting-cursor"></a>

## 佣金流水序号超过双精度整数范围，按页查会漏一条

**解决什么问题？** 佣金展示已有 Valkey 索引，按精确的已发布序号倒序翻页。如果把大整数直接塞进 ZSET 分数，9007199254740992 与 9007199254740993 会存成同一个分数。默认同分按成员字符串打破平局，按分数排他续查仍会跳过同分的未读项。

**怎么用？** 只在已有可重建缓存且权威序号不可变、在账户内唯一时采用。MySQL 权威表决定已发放状态和发布顺序；示例输入是合成的已发布序号。投影写入端用整数或原始十进制字符串转为固定 20 位 ASCII 数字，再拼接展示引用；不要经浮点、JavaScript Number 或 Lua `tonumber`。在独立的版本键把每条的 score 固定为 0，查询端用 `ZRANGE … BYLEX REV`；首屏上界为 `+`，下一页用上一页末尾整个成员的排他上界。原样重发相同成员不重复。索引和游标须绑定账户、索引版本、筛选和方向；旧索引换版要求客户端重查。账面余额、实发总额和严格对账仍以 MySQL 为准。

```text
ZADD posted:account7:v1 NX 0 00009007199254740993:A-middle
ZRANGE posted:account7:v1 + - BYLEX REV LIMIT 0 2
ZRANGE posted:account7:v1 (00009007199254740993:A-middle - BYLEX REV LIMIT 0 2
```

```sh
python3 -B labs/valkey-warehouse-leaderboard-ties/verify_lex_cursor.py \
  /path/to/valkey-server /path/to/valkey-cli
```

[实测](verify_lex_cursor.py)使用 Python 标准库与 Valkey 8.1.12，在自己的临时实例中运行。2026-12-23 托管 Debian 13 x86_64、Python 3.12.16：三个相邻序号中两条分数相等，错误首屏为 C、Z 并漏掉 A；字符串范围正确取得 C、A，再取 Z。首屏后追加 D 不挤进续页，刷新看到 D。这不是冻结快照；补录较小序号、删除或投影尚未追平都可能改变可见清单。未接 MySQL、客户端框架、分片或实际佣金。数据库能直接按索引翻页时优先用 [MySQL 实时清单与固定对账](../../docs/scenarios/commission-settlement-replay.md)。[ZADD](https://valkey.io/commands/zadd/) · [ZRANGE](https://valkey.io/commands/zrange/) · [Valkey 8.1.12](https://github.com/valkey-io/valkey/tree/8.1.12)。

<a id="score-tiers"></a>
## 活动奖励前三个分数档，第一名有两人怎么算？

**同一个分值只占一档。** 先核对活动文案。假设七人成绩为 100、100、90、80、80、80、70，第一名并列时，三种承诺的结果如下。

| 承诺 | 选择办法 | 本例 |
| --- | --- | --- |
| 只给前三人 | 用已公布的同分规则打破平局 | 3 人 |
| 取前三个位置并包含末位同分 | 取第三人的 90 分作边界 | 3 人 |
| 奖前三个不同分值 | 取 100、90、80 三档，整档入围 | 6 人 |

第三档的比赛名次是第四，不能用比赛名次小于等于三过滤。只有活动明确按不同分值奖励，才用下面的接口。限额不足时不自动改成固定席位。其他规则见[排行榜奖励选型](../../docs/scenarios/leaderboard-award-cutoff.md#score-tiers)。

### 接在封榜之后、确认资格之前

1. 结榜方提供独立冻结明细 `manifest`，每人一对会员号和积分。仅限全员参评且有 1 至 100 人的榜，会员号是无前导零的正整数文本，积分为 0 至 2^53−1 的整数。写入前校验，禁止从待核对的有序集合反生成清单。
2. 按 [TierRule](score_tiers.py) 创建规则。示例租户 7、活动 21、期次 1、版本 3，已封榜键为 `closed:7:21:1:v3`。由 [preview](award.py) 调用 [cutoff.lua](cutoff.lua) 一次核实人数并取回**整榜**，按积分与数值 ID 降序排列。Python 比对全部会员和分数，连未入围者也要一致。档数多于实际分值数时只选现有分档。
3. 每人消耗一个名额。审批前调用 `places()` 核对预算，席位序号唯一，比赛名次保留跳号。同档次序只影响展示。获批后把可信审批对象原样交给 [confirm](award.py)，用本机 SQLite 的期次唯一约束和单次事务确认名单。新库先调用一次 `initialize(path)`。

```python
from award import confirm
from score_tiers import TierRule, review

rule = TierRule(7, 21, 1, 3, expected=7, tiers=3, budget=6)
approved = review(cmd, rule, manifest)
places = approved.places()
# 仅在审核通过后调用，path 指向已初始化的名单库
receipt_id, rows = confirm(path, cmd, approved)
```

`cmd` 是本例对本机服务的命令适配器，见[完整调用](verify_tiers.py)和[隔离服务](verify.py)。组合使用的是同一实验目录的模块。生产接入需自行持久保存已批准的完整输入和规则，不能从客户端接收随意构造的批准对象。

### 失败和恢复

- 首次确认要求冻结版本不再变动。Valkey 查询与 SQLite 写入之间没有跨库事务。缺键、人数不符或明细不符时先恢复原冻结版，不得按实时成绩重选。这里没有验证封榜来源的真实性。
- 预算不足时整批停止，需重新安排预算和审批。写入首席后失败会整批回滚。重试使用同一批准对象，若 SQLite 已提交则逐席核对回执，无需再读缓存。同一期换规则即使成员重叠也不能覆盖。
- 此处只确认资格。另有[Redis 分档后发固定积分](#tier-wallet)。未验证外部发奖、已有审批恢复服务或冲正。不适用于大榜，不能截前 100 人冒充全量。

### 运行与结果

在仓库根执行。需要 Python 3.9+（含 sqlite3）、curl、tar、make 和 C 工具链。[脚本](verify.sh)下载并校验 Valkey 8.1.12 源码，在临时目录构建，使用回环地址上的独立实例。已有对应二进制时可用第二条命令单跑新例。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey
# 或替换以下两个路径
python3 -B labs/valkey-warehouse-leaderboard-ties/verify_tiers.py /path/to/valkey-server /path/to/valkey-cli
```

2026-12-24，macOS 26.5 arm64、Apple clang 21.0.0、Valkey 8.1.12、Python 3.13.7、SQLite 3.50.4。实测两个线程同时通过确认前检查，最终共用一份回执，席位依次是 2、1、3、11、10、9。删除榜单后再用原审批重试仍返回六席。

```text
top 3 positions with ties: 3; top 3 scores: 6; ranks=1,1,3,4,4,4
budget=5, duplicate ID, changed non-winner, first insert failure: 0 releases
two confirmations: 1 release, 6 seats; rule switch blocked; cache-free retry OK
```

参考 [有序集合](https://valkey.io/commands/zrange/)、[分数精度](https://valkey.io/commands/zadd/)、[官方测试](https://raw.githubusercontent.com/valkey-io/valkey/8.1.12/tests/unit/type/zset.tcl)、[版本](https://api.github.com/repos/valkey-io/valkey/releases/tags/8.1.12)。

<a id="tier-wallet"></a>

## 第三档多人并列，发完其中一人后进程退出，如何补发？

**建议按原审批和个人流水恢复。** 适用全员参评、最多 100 人、最多 1000 笔正整数计分事件的封闭活动，允许逐人到账。此处档位只决定资格，奖励统一 100 分。要求整批同时可见时不适用。不同档位发不同积分时见[各档计价](#graded-wallet)。[选择入围规则](../../docs/scenarios/leaderboard-award-cutoff.md#tier-wallet)

1. 用 [TierRule](score_tiers.py) 设置七人、三档、预算六人。按[封榜流程](settlement.py)在 SQLite 写事务中记入连续流水，用可信末序号调用 `seal_tiers`。七人依次得 100、100、90、80、80、80、70 分。Redis 有序集合供 `prepare` 核对整榜，`approve` 保存独立审批号与完整决议。人数超预算时停止。
2. 调用 `publish`。冻结键丢失时从封账记录重建，已存在但不一致则停发。审批未发布时钱包拒绝入账。发布后用[独立钱包](wallet.py)的 `pay_round` 读取 SQLite 回执，固定包含分档决议摘要的计划。恢复时无需 Redis 在线。
3. 在 PostgreSQL 用同一租户、活动、期次和会员的唯一流水防重。流水与个人余额一起提交，冲突则核对已有记录。失败按原标识重试，不能用新榜或改档计划覆盖已付记录。余额与流水不符先停发查账，真实冲正需另建流程。

按[积分库依赖和初始化步骤](#points-wallet)准备非 root 环境，在仓库根执行：

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2。[tier_payout](verify_wallet.py) 两轮核对七个账户和逐人流水。席位会员依次为 2、1、3、6、5、4，名次 1、1、3、4、4、4。第四笔提交后子进程退出，改成两档的另一份已发布回执被拒。按原审批补齐 5 和 4，最终六人各 100 分，7 号零分。

```text
PASS tiers: 400 committed, changed plan blocked, resumed 200, replay 0, total 600
```

本次未测试 Valkey 与积分库联调、第三方发放、跨机故障或真实封账认证。参考 [Redis 排序](https://redis.io/docs/latest/commands/zrange/)、[Redis 7.4.12 实现](https://raw.githubusercontent.com/redis/redis/7.4.12/src/t_zset.c)、[SQLite 事务](https://www.sqlite.org/lang_transaction.html) 和 [PostgreSQL 事务示例](https://www.postgresql.org/docs/17/tutorial-transactions.html)。

<a id="graded-wallet"></a>

## 前三档每人分别奖 300、200、100 分，怎样避免并列超支？

**按不同分值确定档序，用实际人数核对总额。** 适用于同档每人都拿完整奖励、允许逐人到账的全员小榜。[判断活动口径](../../docs/scenarios/leaderboard-award-cutoff.md#graded-wallet)时，先排除固定人数、固定单价和每档平分奖池。

| 分值 | 比赛名次 | 人数 | 每人奖励 | 小计 |
| --- | --- | ---: | ---: | ---: |
| 100 | 1 | 2 | 300 | 600 |
| 90 | 3 | 1 | 200 | 200 |
| 80 | 4 | 3 | 100 | 300 |

1. 沿用[封榜和固定奖励流程](#tier-wallet)，把规则换为 [GradedRule](score_tiers.py)。示例用 `GradedRule(11, 21, 1, 3, expected=7, tiers=3, budget=6, points=(300, 200, 100), point_budget=1100)`。每档必须有一个正整数单价，按分值从高到低排列。第七人 70 分不入围。
2. [seal_tiers](settlement.py) 将规则和计分结果一起封存。Redis 复核整榜，审批先验人数再验实际总积分。预算不足拒绝审批，不截掉同档会员。须走新审批流程解决预算差额，禁止覆盖已封存规则。
3. 发布后 [pay_round](wallet.py) 固定审批身份与单价表。按会员唯一流水和余额在同一事务入账。中途退出后重新提交原期次与审批号，不能改用新单价。若账实不符先暂停核查。上限只约束本期，不预占跨活动共享资金。

按[钱包依赖和环境](#points-wallet)准备非 root 环境，从仓库根运行：

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、Redis 7.4.12、PostgreSQL 17.8、psycopg 3.3.2。[graded_payout](verify_wallet.py) 核对七人余额和六笔流水。审批预算 1099 时不能发布。预算正好时，第三人提交后子进程退出。换成 250、240、120 分仍合计 1100，钱包拒绝切换。恢复原案后会员 1 至 7 余额依次为 300、300、200、100、100、100、0。

```text
PASS graded: 1099 blocked, 800 committed, equal-total swap refused, +300, replay 0
```

固定积分和其他规则回归通过。未验外部发奖、跨活动共用积分池或整批原子可见性。组件资料沿用[固定积分联调](#tier-wallet)。
