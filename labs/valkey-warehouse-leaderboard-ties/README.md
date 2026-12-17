# Valkey Sorted Set 按业务规则处理仓库排行榜并列

仅查名次可直接看下面的例子。需要结榜时核对预算和保存唯一名单，见[入围资格确认](#award-confirmation)。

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

覆盖单机合成榜和本地文件库。未测试真实封榜、鉴权、审批持久化、实际发放、集群切换、离线大榜或掉电。候选上限是本例选择，读脚本执行期间会阻塞其他命令，生产阈值需结合成员长度、延迟与资源评估。

官方资料包括 [Redis ZRANGE](https://redis.io/docs/latest/commands/zrange/)、[EVAL_RO](https://redis.io/docs/latest/commands/eval_ro/)、[分数精度](https://redis.io/docs/latest/commands/zadd/)、[Valkey ZCOUNT](https://valkey.io/commands/zcount/)、[脚本原子性](https://valkey.io/topics/programmability/)、[SQLite 事务](https://www.sqlite.org/lang_transaction.html)和[原子提交](https://www.sqlite.org/atomiccommit.html)。
