# MySQL：一人限领与活动总量要同时守住

**解决什么问题？** 活动发两张券，每人只能领一张。A 的第二个不同请求应拒绝，但不能占掉留给 B 的那张；A 用第一个请求重试则要拿回原券编号。最后一张被领完后也一样，成功回执不能变成「已领完」。

**怎么使用？** 在领券/发券服务共享同一套发券事务：用活动行保护总供应、用成员行记录领用次数、用请求唯一键还原原始领取结果。发券成功才同时增加两种计数并写一张发券凭据，拒绝不耗用任何额度。这里的总量是**发行张数**，不是当前可用数或已经核销数。

授权消息会乱序时，先看[缺号、冲突与补交](#consent-events)。只有最后一条退出没到时，见[独立末号核对](#consent-tail)。

1. 在 MySQL 8.0/InnoDB 创建[发券、资格和批次相关表](schema.sql)。主键包含租户和活动，成员额度再加成员 ID，成功请求键作用域内唯一。示例的两个限额都必须大于 0；接到旧 `per_limit` 前确认 0 的真实约定、有效期、运营补发、注销、不同入口是否共用同一限额，不照搬。
2. [领券写入过程](check.py)在短事务内按「活动 → 原请求 → 定向活动的资格 → 成员」取当前锁。先看成功回执，同活动、同请求、同成员返回原 ID；请求冲突时不对其他成员返回原 ID。没有回执才检查成员配额和活动余量。多入口使用同一锁顺序；仅修改 MySQL 当前活动和成员，不在持锁期间调用外部发券接口。
3. 只有券、成员计数和活动计数都写完并提交后，才回复发券成功。锁等待超时、断开或未知提交不要当成「没券」；回滚不完整事务，恢复时先使用原请求号查询已提交回执，再按同键重试。本例把真正的业务拒绝返回给本次请求，不为拒绝存终态回执；若接口承诺重复拒绝必须得到固定结果，需要另行定义。不要根据自增主键是否连续推断已发数量。
4. 订单超时返还的是[同一张已发券的使用权](../../docs/scenarios/order-unpaid-timeout.md#timeout-coupon-return)，不是发一张新券。除非另有明确业务规则和审计事件，不因此减少已领人数或增加未发行库存。

**方案取舍。** 同活动一把锁适合先保证发券事务正确，容易对账，但热活动会串行。更高吞吐可考虑预分配活动额度或持久化领取队列等设计；改变按到达顺序、公平性或重试口径前先做容量和故障测试。本轮不验证 Redis、队列或任何高并发吞吐提升。

## 运行和核对

macOS arm64 或 Linux x86_64，非 root、Python 3 和 pip、curl，macOS 另需 tar 和 shasum，Linux 另需 dpkg-deb。在仓库根目录运行以下命令。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh
```

默认下载并校验 MySQL 发行包，Linux 还校验 libaio。脚本临时安装 PyMySQL，启动隔离实例后清理。2026-12-15，OpenAI 托管 Debian 13.7、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。

| 合成对照 | 真实数据库核对 |
| --- | --- |
| 2 张库存、每人 1 张；A 同时用两个不同请求 | 第二个请求实际等活动行锁，随后拒绝；活动已发 1，A 已领 1，凭据 1。A 原键回原券，B 仍能领第 2 张 |
| 剩 1 张时 A、B 各请求一次 | 第二条连接实际等锁，售罄拒绝。A 售罄后重放仍拿原券，只发 1 张 |
| 活动总量 3、每人 2 张 | 写完但未提交时另连不可见，回滚后三个事实都没增加；重跑和第二笔实际发 2 张，第三笔拒绝 |

通过 `performance_schema.data_lock_waits` 观察真实等待。跨租户同号活动未被改，复用 A 的请求号绑定 B 时拒绝。未验证真实平台、消息入口、过期后再领、吞吐、实际提交断线或生产计数迁移。

官方资料：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [行锁等待观测](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)。

<a id="grant-validity"></a>

## 领取后 24 小时有效，与全活动同一截止时间

**解决什么？** A 零点领券，B 六点领券。领取后 24 小时有效时，两张券应差六小时到期。管理员后来把规则改为 48 小时，原请求重试不能顺手延长已发券。固定结束的活动则应让两张券在同一时间到期。

**怎么用？** 对「编辑仅影响新发券」的同库业务，在原领券事务中同时保存领取时刻、规则版本和这张券的截止时刻。重复成功请求回原券与原截止；模板负责新券，不再给旧券重新计时。券包和结算读同一个截止，`查询时间 >= 截止时间` 就过期；取消订单只解除原占用，不动截止。

1. 发券服务按原顺序锁活动、校验请求和额度。规则发布也先锁同一活动，再更新有效期规则；避免按两个不同的快照发券。
2. 仅新领成功时，在持锁后发一个独立的 `SELECT UTC_TIMESTAMP(6)` 取受理时刻，不把进事务、排队或等待前已取的时间当成受理时刻。测试可注入固定日期，业务接口不接受客户端自行指定领取时刻。
3. 按当前规则取固定截止或「受理＋时长」。把有效期明细和领券、两份额度一并提交；缺规则、已超过固定截止或写失败均回滚。仅解锁旧订单占用不应重算截止。已领券但没有可核对的历史截止时，先对账，不从当前模板猜测。
4. 示例把 UTC 时点存在 `DATETIME(6)`，应用、SQL 参数和序列化都明确按 UTC；界面按产品时区转换。不等于本地自然日，也不定义活动截止是否截短滚动期限。需要追溯改期时应有显式补发、撤销或额度政策，不应静默改日期。

**运行：** 仓库根执行 `sh labs/mysql-coupon-claim-quota/verify.sh --validity`；不加参数跑原配额实验。依赖同上，脚本校验并临时解包真实 MySQL。见[扩展表](validity.sql)和[领取与消费断言](verify_validity.py)。

2026-12-15，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。滚动两张次日 00:00／06:00，固定两张都在次日 12:00（UTC）。已成功的 24 小时原券在改 48 小时后仍返回原截止，已回滚的请求按新规则领取，缺规则不留下任何发券或配额写入。到期瞬间券包判过期、结算拒占用；解除原占用后截止不变、不能再次占用。另核对一次真实数据库 UTC 时钟路径。

这里仅验证同库数据与简化的券包、占用、解除 SQL，不是现有券包、关单服务或生产商城的联合运行；未验证跨库同步、模板发布竞争下的时钟边界、历史迁移或主动追溯改期。实际产品的滚动天数、时区与上限应先明确。[MySQL 日期与时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL 8.0.46 官方源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。

<a id="targeted-audience"></a>
## 回流名单导出后，会员撤回同意怎么办？

**解决什么问题？** 一次活动每人一张、总计两张。名单算好后仍会有人退出。退出已提交就不能再给他发新券，发过的原请求必须能找回同一张券，失败不占额度。

**建议怎么使用？** 以发券事务内的当前资格为准。如果五个标志都在一张小表里，优先用 SQL 直接筛候选，沿用下述复核。已有批量集合运算时可用[位图筛选](../roaring-bitmap-coupon-audience/README.md#targeted-audience)。本例实测后者，完整复制数据有成本，没有做吞吐比较。若重新同意必须重新入选，见[按同意版本发券](#consent-generation)。

1. 用[空库表结构](schema.sql)显式区分普通和定向活动，创建后固定类型。每租户、活动、会员只保留一行资格。业务端负责把回流、同意、退款、测试、屏蔽事实准确写入同库。示例仅用合成数据，未验旧表迁移。
2. [联调脚本](verify_audience.py) 的 `shortlist` 在发券事务外按租户和活动一次读取，经标准输入送 Java。只保留回流且同意、未退款、非测试、未屏蔽的会员。任务端用可信身份生成 `return:<十进制会员号>`，在该租户和活动内跨批次复用。不同入口需协调请求号空间，不能让客户端指定身份。
3. 每人一次 `dispatch`。在[发券入口](check.py)先锁活动，定向任务传入普通活动就拒绝。查原请求，同人返回原券，换人报冲突。新请求只要活动是定向的，都用主键锁读资格，缺行或任一标志不符即拒绝。通过后才检查额度，同事务提交会员计数、总量和券。撤回也先锁活动再改该会员行。活动热点会串行。
4. 先撤回并提交，即使旧快照看见同意也拒发。撤回回滚则资格仍在。先发券并提交，随后退出只阻止新发，原券不撤销。提交前断连回滚后以原键重试。若提交结果不明，先查成功回执再按原键重试，不能从刷新后的名单推断谁领过。拒绝不落成功回执，重新同意后可能改变结果。这条当前资格路径不隔离再次同意前后的批次。未验证提交响应丢失、跨库延迟、发放顺序公平性或外部通知。

在仓库根目录以普通用户运行，依赖见上文，另需 JDK 17+。脚本校验下载的位图包，编译 Java，启动本机临时 MySQL，自动检查 TLS、隔离级别、真实锁等待和三账，然后清理。无需连接已有库。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh --audience
sh labs/mysql-coupon-claim-quota/verify.sh
sh labs/mysql-coupon-claim-quota/verify.sh --validity
```

联调从零券、零计数开始。可在 `exercise` 最后用临时库观察连接复核以下查询，脚本已有对应断言。12 撤回成功，最大号的撤回回滚，另一位大号先断连再重试成功，99 最后遇到售罄。应得到总数 2，两名大号各 1、各一张券，其他活动和租户仍为零。

```sql
SELECT tenant,campaign_id,issued_count FROM campaign ORDER BY tenant,campaign_id;
SELECT member_id,claimed_count FROM member_claims WHERE tenant=7 AND campaign_id=1;
SELECT member_id,request_id,coupon_id FROM entitlement WHERE tenant=7 AND campaign_id=1;
```

2026-12-18 在 macOS 26.5 arm64、JDK 21.0.5（release 17）、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB REPEATABLE READ 与 RoaringBitmap 1.6.29 上实测，两次独立实例输出一致。原配额与有效期回归通过。本轮未跑 Linux。用[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)复核当前行，用[等待关系](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)确认确实争锁。会员号按[无符号整数范围](https://dev.mysql.com/doc/refman/8.0/en/integer-types.html)传递。

```text
PASS MySQL 8.0.46 TLS -> RoaringBitmap 1.6.29 candidates (12, 99, 9223372036854775808, 18446744073709551615)
PASS ordinary campaign: not_targeted (0, (), 0)
PASS no consent, not returning, refund, test, blocked, other campaign/tenant: zero issued
PASS withdrawal committed: old snapshot saw consent=1, locking read refused, counts=0/0
PASS withdrawal rolled back: uint64 max issued and replayed once
PASS disconnect before commit rolled back; grant before withdrawal kept original receipt only
PASS refreshed candidates (99, 18446744073709551615) issued members (9223372036854775808, 18446744073709551615) counts=2/2
```

<a id="consent-generation"></a>
## 会员重新同意后，旧批次能否继续发券？

**解决什么业务问题？** 昨晚圈人时会员已同意，今天先退出、又重新报名。任务重试看到的仍是同意。活动若要求每次新报名都重新入选，就需要辨认当时是哪一次同意。

**建议怎么使用？** 和业务方先确认撤回是否永久终止旧批次对该会员的发放资格。允许按发券当下判断时，保留[当前资格方案](#targeted-audience)，无需持久化候选。要求重新入选时，选下述严格模式，代价是保存每批名单并维护同意变更历史的版本号。两者都复核当前退款等排除条件。简单人群可以用 SQL 计算，本次实测沿用 Java 位图链路。

### 接入顺序

1. [空库建表](schema.sql)时固定活动策略 `targeted`。0 为普通，1 只看当前资格，2 还要同一本地授权版本。3 用[按序号保存的授权事件](#consent-events)。所有修改资格的入口按活动、会员行的顺序加锁。以同库有效事实为准，`consented` 每次切换由触发器推进 `consent_version`，重复写同一值不推进。所有模式下资格行都禁止改主键或删除重建。本地授权撤回写 0。不能靠删除数据重置版本。
2. [freeze](verify_consent.py) 在写事务开始前，用自动提交连接的[同一次查询](verify_audience.py)取五个标志和版本，再将会员号及标志交给 [RoaringBitmap](../roaring-bitmap-coupon-audience/README.md#targeted-audience)。只按返回的 ID 从原快照取版本。批次头和明细同事务写入，空名单也保留头。批号由可信任务分配，租户和活动内唯一。提交后按只读名单使用。触发器拒绝修改活动策略以及改写或删除已入选的明细。仍要限制写入权限，只有建批流程可插入明细，不能另向旧批次追加成员。重复建批会冲突，应按原批号查库续跑，禁止用新快照覆盖。未成功持久化的名单不可投递。
3. 在[统一发券事务](check.py)传入批号。锁定活动后先按原请求查回执。对同一会员，`return:<会员号>` 跨批次保持不变，已成功时返回原券，`source_batch` 仍指首次成功批次。换人返回冲突。首次发放锁读当前资格，核对租户、活动、批号、会员及同意版本。缺批号、未入选、版本过期分别返回 `batch_required`、`not_selected`、`stale_consent`，均不扣额度。只有全部通过才更新个人和活动计数并发券。
4. 旧版本失效后不能替旧任务改绑新版本。重新圈人并分配新批号，未领者才可新发。断连后先按原请求查回执，若未提交则重试时再次判断资格。原请求查回不表示该批次又获准发券。撤回不自动作废已发券。实测会员 12 用批次 10 的原请求重放，查回批次 13 发出的券，不能计入批次 10 的发放量。
5. 同意版本只跟踪退出和重新同意。退款等其他标志按发券时的值复核。实验中会员 99 入选后退款被拒，清除退款标志后原批次可发，演练随即回滚。若退款要永久作废旧名单，也需为该条件记录变更并参与比对。

### 运行与核对

普通用户、Python 3.9+、curl、JDK 17+。在仓库根运行，复用[脚本](verify.sh)的临时 MySQL 与位图依赖。合成租户 7 里，活动 1 为当前资格对照，活动 4 为严格模式，活动 5 检查空名单和活动隔离。初始都没有已发券。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh --consent
```

脚本自动查账。手工复核可在 `exercise` 末尾用同库观察连接执行以下查询，退出后临时实例自动删除。活动 4 的两张券分别来自批次 13 和 10，会员各计一次，活动总数为 2。

```sql
SELECT e.member_id,e.source_batch,m.claimed_count,c.issued_count
FROM entitlement e JOIN member_claims m USING(tenant,campaign_id,member_id)
JOIN campaign c USING(tenant,campaign_id)
WHERE e.tenant=7 AND e.campaign_id=4 ORDER BY e.member_id;
```

2026-12-18，macOS 26.5 arm64、JDK 21.0.5、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB REPEATABLE READ（回环 TLS）、RoaringBitmap 1.6.29。两次独立实例得到相同结果。真实等待通过 `performance_schema.data_lock_waits` 确认，包含变更提交、回滚及两批同时发放。会员 12 在快照后先撤回再同意，旧批冻结版本 1，当前版本 3。第二次竞争中旧读视图为 3，锁读为 5。另一会员取无符号 64 位最大值，授权未变。

```text
PASS current eligibility: old list issued after 1 -> 0 -> 1
PASS frozen=1 current=3 stale_consent; reused, missing or foreign batch blocked; 0/0
PASS policy downgrade and candidate rewrite/delete rejected; original batch stale
PASS delete and identity change rejected; current refund overrides frozen selection
PASS refund flag cleared: same batch eligible again; probe rolled back
PASS old snapshot v3 waited for v5 and refused; precommit disconnect left 0/0
PASS rollback kept v5; batch 10 replay found the original coupon from batch 13
PASS concurrent batches 10/14: uint64 max issued once; sources 12=13 max=10; 2/2
```

单活动锁会串行，名单全量读取占用内存。仅覆盖同库、活动策略固定、名单不可变、资格按顺序写入的前提。这组测试未验证历史迁移、外部撤回延迟或乱序、灾备回退、数据清退与提交响应丢失。合成乱序输入另见[授权事件回放](#consent-events)。若事实源在外部，先确认变更是否已同步，不能凭本地版本承诺立即停发。

[一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [触发器](https://dev.mysql.com/doc/refman/8.0/en/trigger-syntax.html)

<a id="consent-events"></a>

## 第 3 条同意先于第 2 条撤回到达，昨晚圈的回流券还能发吗？

**解决什么业务问题？** 会员 12 第 1 条消息同意，进入批次 21。第 3 条也是同意，先到了。若只保存序号最大的状态，发券时看不出中间有过退出。另一个会员 13 已撤回，再收到第 1 条的重投。按到达顺序覆盖会把他重新选中。把两种输入直接写入旧的本地同意字段，回环对照中各误发了一张。

**建议怎么使用？** 只在有明确顺序契约、退出即终止本次报名时使用本节。先保留每条已收到的事实，发现缺号或同号异值就暂停该会员的新发。补齐后从最近一次退出重新判断名单。若同意直接在本库按顺序修改，选[冻结本地同意版本](#consent-generation)更简单。若业务允许按发券时的当前状态决定，见[当前资格](#targeted-audience)。

### 接入条件和流程

假设每个租户、活动、会员只有一个权威来源。事件序号从 1 连续递增，不重置、不跨会员共享，`1` 表示同意，`0` 表示撤回。源端必须支持按原序号补交。只收到第 1 条时，看不出第 2 条是否还在路上。若要求外部一撤回就绝对不能发，需要能与发券协调的权威确认。本例不能提供这个保证。

1. 在[空库建表](schema.sql)时固定 `targeted=3`，按活动登记会员，`campaign_audience.consented` 固定为 0。仅以事件判断同意。升级所有发券和授权写入端，关闭老写入权限。示例固定租户 7。接入时租户、活动和会员必须来自可信上下文。
2. 消费端在显式事务内调用 [receive](consent_events.py)。先锁活动，再锁会员和该会员的事件。表里保存序号和授权值，原始报文需由来源留档。相同序号、同一值重投只读回现状。同号不同值分别保存，触发器阻止改写和删除。**缺号或冲突也应提交记录，提交后才确认收件。** 事务失败先回滚，提交结果未知时重放原事件，不另编新号。
3. [freeze](verify_consent.py) 传 `policy=3`。一次一致性读拿到资格和事件，按会员判断能否新发，再交给 [RoaringBitmap](../roaring-bitmap-coupon-audience/README.md#targeted-audience) 筛选。候选表的 `consent_version` 存当前连续同意的起始序号，即最后一次撤回的下一号。没有撤回时从 1 开始。不要拿本地状态触发器的版本与它比较。
4. [claim](check.py) 在显式事务内先锁活动并查原回执。新发再锁读当前资格、事件和冻结候选，核对同意版本、退款等条件，最后更新活动、会员计数并写券。即使圈人时符合条件，等锁期间提交的撤回或缺号也能拦住新发。成功后重试原请求仍返回原券，已发券是否撤销由另一项业务决定。

| 状态 | 处理办法 |
| --- | --- |
| `consent_missing` 或 `consent_gap` | 无记录或内部缺号。按原号补齐再查。若中间只是重复同意，原报名仍有效。 |
| `consent_conflict` | 同号异值。隔离该会员，保留两份记录交给来源核对。后续更高序号不能抹掉冲突。本例不自动解封。 |
| `ineligible` | 已退出或命中当前排除条件。重放更早的同意不会恢复资格。 |
| `stale_consent` 或 `not_selected` | 原批次属于过去的报名或未选中。按新批次重新圈人，不向原批追加会员。 |

### 运行与核账

从仓库根目录运行，普通用户，macOS arm64 或 Linux x86_64，准备 Python 3.9+、pip、curl、JDK 17+，Mac 需要 tar 与 shasum，Linux 需要 dpkg-deb。[脚本](verify.sh)下载 MySQL 和 RoaringBitmap、核对摘要，临时安装 PyMySQL，启动隔离实例，结束后清理。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh --events
```

[测试入口](verify_events.py)的 `exercise` 在临时实例结束前核对以下结果。可在同一观察连接中查看原发券批次和当时冻结的报名。

```sql
SELECT e.member_id,e.source_batch,c.consent_version
FROM entitlement e JOIN audience_candidate c
  ON (c.tenant,c.campaign_id,c.member_id,c.batch_id)=
     (e.tenant,e.campaign_id,e.member_id,e.source_batch)
WHERE e.tenant=7 AND e.campaign_id=4 ORDER BY e.member_id;
```

**2026-12-20 实测**　macOS 26.5 arm64、OpenJDK 25（编译目标 17）、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB REPEATABLE READ（本机回环 TLS）、RoaringBitmap 1.6.29。独立实例重复运行得到相同结果。通过 `performance_schema.data_lock_waits` 观察争锁。

```text
PASS missing consent, legacy writes, no batch, mixed consent and autocommit blocked
PASS events 1,3: old snapshot waited, gap blocked claim and shortlist; disconnect kept gap
PASS late withdrawal 2: epoch 1 -> 3, batch 21 stale, batch 22 excluded; replay 1 cannot reopen
PASS conflicting applied/pending values retained; fill, UPDATE and DELETE cannot clear them
PASS issue before revoke kept receipt; no transition or rolled-back withdrawal kept epoch 1
PASS member/batch/epoch ((12, 23, 3), (16, 21, 1), (17, 21, 1)) issued=3 coupons=3; replay survived new gap and conflict
```

会员 12 在缺号期间未入选批次 22。补第 2 条时提交前断连，缺号仍在。原号重试成功后，第 3 条成为新报名起点。两次并发发放只从批次 23 发出一张。会员 13 的旧同意重投无效。14 和 15 在已连续和有缺号两种情况下遇到冲突，均未发券。16 先领券再撤回同意，原券仍能查到。17 连续同意且后续撤回回滚，仍从批次 21 领券。最终活动已发 3 张、三名会员各 1 张、券记录 3 条。

只适用于可全量读取的小规模历史。圈人读取整个活动，发券锁读会员的全部事件，单活动写入串行。未接真实授权中心或消息队列，未验证上游漏发尾部事件、序号重置、自动修复冲突、归档清退、灾备回退或线上吞吐。

参考 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[锁等待](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)与 [RoaringBitmap 1.6.29](https://github.com/RoaringBitmap/RoaringBitmap/tree/1.6.29)。

<a id="consent-tail"></a>

## 最后一条退出没到，回流券还能按原名单发吗？

**解决什么问题？** 会员先同意（1），再退出（2）。发券库只收到 1，因而看不到任何缺号。若授权中心能独立确认该会员已到 2，旧批次必须停止向他新发，其他会员仍可按各自条件领取。已提交的券要能查回。

**建议怎么使用？** 能从权威来源额外取得每位会员的最新事件序号（下称末号）和观测时间、允许短暂观测延迟时，再考虑本节。只有同库事务就用[本地版本](#consent-generation)。只有单路消息就用[缺号保护](#consent-events)，它能发现 1、3 中间少了 2，但看不到末尾还缺几条。拿消费进度、位图生成时间或本地最大号充当独立末号会失去这层保护。

### 两处接入，一次发券决策

1. **授权同步。** 在[新建表](schema.sql)的活动固定 `targeted=4`，示例租户 7，按活动和会员区分授权流。沿用从 1 递增、可补交、不会重置的事件号。会员先入资格表，本地 `consented=0`。在显式事务中分别调用 [receive 和 confirm_head](consent_events.py)，前者保存原序号与同意值，后者写入独立读取的 `observed_ms`（UTC Unix 毫秒）和 `head_seq`（正整数）。外部读取在事务外完成。即使发现缺号或冲突也要提交事实，提交成功才确认收到。重试携带原始时间。
2. **圈选。** [freeze(conn, 6, batch, policy=4)](verify_consent.py) 在一个一致性读里同时读取资格、事件与末号。满足下表条件的会员才把同意标记送入 [RoaringBitmap 筛选](../roaring-bitmap-coupon-audience/src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java)。退出之后第一次同意的序号作为报名版本随候选保存。即使圈出空名单也占用批号。名单可能在落盘前过时。
3. **新发。** [claim](check.py) 在显式事务中先锁活动、核对请求与会员，已成功的相同请求直接返回原券。其余走会员资格、授权事件、末号、批次候选和领取计数的锁定读。获取这些锁之后单独执行 `UTC_TIMESTAMP(3)` 取数据库时间，避免用开始等锁时的旧时间。在当前报名版本匹配、额度允许时，同事务写发券凭据、两种计数和 `consent_grant_check`。这条记录通过外键关联同一会员的券与实际采用的观测。请求响应丢失按原键重试，不重写证据。

| 看到的信号 | 新发处理与恢复 |
| --- | --- |
| 没有观测、时间在未来或年龄达到 60 秒 | 暂停。检查时钟或获取新观测。旧记录重送不续期。未来时间在数据库时钟追上前不可用。 |
| 同一观测时间有不同末号，或按观测时间排序后序号曾回退 | `head_conflict`。保留矛盾，后来更大的号也不能抹平，交权威端核查，示例没有自动裁决。 |
| 事件有内部缺号或同号异值 | 按原号补齐或停发查冲突。即使最大号相等，也不能跳过检查。 |
| 本地最大号小于新鲜末号，或反过来 | 前者 `consent_tail`，从授权源补缺失的尾部。后者 `head_behind`，等独立观测追上。两者均不扣额度。 |
| 序号相等、事件完整、当前同意 | 仍要核对资格和报名版本。连续同意不换报名版本，退出后再同意须重新圈人。 |

**时间边界。** 60 秒为示例选择，检查时满足 `0 <= checked_ms - observed_ms < 60000`。这仅约束决策时所见观测的年龄。两路一起延迟时，旧观测若仍新鲜，发券仍可能先提交。会员 13 就演示了这个顺序。若要求撤回即刻阻止发券，需要让撤回和授权发放在权威端有共同的先后顺序，不能靠缩短时间窗承诺。这里没有撤销已发券或外部补偿。

### 运行与核对

仓库根目录，普通用户，Python 3.9+、pip、curl、JDK 17+，macOS arm64 需 tar 和 shasum，Linux x86_64 需 dpkg-deb。[启动脚本](verify.sh)默认临时下载依赖并校验 MySQL 和位图库。已准备发行包时可指定 `LAB_MYSQL_MAC_ROOT`（解包根目录）、`LAB_PYMYSQL_DIR` 和 `LAB_ROARING_JAR`。脚本使用独立回环实例，不需要现有库或账号。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh --tail
sh labs/mysql-coupon-claim-quota/verify.sh --events
```

2026-12-23 在 macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、JDK 17.0.16、RoaringBitmap 1.6.29、MySQL 8.0.46 InnoDB（回环 TLS，REPEATABLE READ）运行。[断言与查账 SQL](verify_tail.py)通过 `performance_schema.data_lock_waits` 按连接确认实际等待。两次独立运行第一条命令得到相同结果。

```text
PASS contiguous event 1 alone issued under policy 3; policy 4 required its own head
PASS head 2 blocked stale reader and batch 22; revoke 2 then grant 3 invalidated batch 21
PASS concurrent retry returned one coupon; grant before head advance kept its receipt
PASS mismatched coupon evidence and edits blocked
PASS late regression, same-time conflict, future head, gap and conflicting events excluded
PASS candidate lock crossed expiry; replay did not renew; fresh observation allowed retry
PASS member/batch/epoch/head ((12, 23, 3, 3), (13, 24, 1, 2)) issued=2 coupons=2 checks=2 after disconnect
```

活动 4 作对照，只收到事件 1 也能发。活动 6 起始为零，会员 12 的旧读视图仍入选，等末号 2 提交后锁读拒发。补退出 2 和同意 3，再确认末号 3，原批 21 已失效、22 未入选，此时仍为零。批次 23 两次争抢返回同一张券。会员 13 连续同意保留版本 1，发放时采信末号 2。会员 17 等候选行锁跨过到期点后被拒，取得新观测再试，提交前断连。最后一行按会员、实际批次、报名版本、采用末号核对，活动 6 只留下两张券、两人各一次、两条核对记录。若刻意去掉尾部比较、改用等锁前的时钟或省略版本核对，三个独立副本分别在上述断言失败。

两路输入均为合成数据，未接真实授权中心或消息队列。只适用于可全量读取的小规模历史，活动行会串行化写入。未测生产吞吐、时钟回拨、旧表迁移、权限隔离或跨库发券。

参考 [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[MySQL 时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)、[锁等待表](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)和 [RoaringBitmap 1.6.29 示例](https://raw.githubusercontent.com/RoaringBitmap/RoaringBitmap/1.6.29/README.md)。

<a id="lifecycle-global-quota"></a>

## 活动停领再重开，活动总额度应怎么续？

**解决什么业务问题？** 一场活动总共发三张，停领前已发两张。重开时旧页面可能还在，请求和后台变更都可能晚到。把已发数清零会多发两张；用新版上限挡掉已成功的旧请求会让用户找不回自己的券。

**建议怎么使用？** 如果只是同一活动临时停领，保留同一活动 ID、会员累计次数和原券台账，只推进活动版本。若业务要独立开新一轮、重新发一批额度，应创建不同活动，不覆盖原账。展示缓存只能减少读取，不决定能否发券。

1. 使用原 [MySQL 表结构](schema.sql)，在活动根行加 `revision` 与 `accepting`（见[例程](verify_lifecycle.py)）。后台暂停与重开、新领请求都先锁该行。后台提交预期版本，旧操作拒绝；重开即便改额度也不能低于已发数，更不能重置已发和会员账。
2. 领取先核对原请求与当前登录会员。原请求成功过就只读回原券；同请求换会员拒绝。新请求必须同时匹配当前版本和可领状态，再走原事务的每人限领与总量账。状态、额度、会员计数和回执的提交顺序以数据库锁为准；任何绕开这条流程的旧发券入口都必须先迁移。
3. 回滚后允许按原号重试。收到过期版本时刷新活动规则并由用户确认，不替用户自动接受变更。已发券的可用性、有效期和撤销另管。后台版本是并发门槛，不代替操作权限与审批。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh --lifecycle
sh labs/mysql-coupon-claim-quota/verify.sh
```

2026-12-21，托管 Linux x86_64、MySQL 8.0.46、Python 3.12.16、PyMySQL 1.1.2。由独立连接在 `performance_schema.data_lock_waits` 确认真实等锁：停领先提交，等待中的新请求被拒；停领回滚，仍发原号。旧页面、过时的后台指令及把上限改到低于两张都被拒。重开后两个会员争最后一张，只有一人成券，活动、会员与原券台账一致，最终共 3 张。已成功请求停领及售罄后均查回原券。未接实际缓存、自然定时停领、跨库、管理权限或压测。[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="cached-lifecycle"></a>

## 旧活动页在停领后写回缓存，会不会多发券？

**解决什么业务问题？** 读活动页的请求先读了旧规则，运营暂停后，迟到的请求又把旧文案写回 Memcached。活动还会重开，但已发出的券不应重置，旧页面也不能消费新版本的配额。

**建议怎么使用？** 已有 Memcached 时仅缓存版本化文案。MySQL 保存启停、规则版本、配额和原回执。展示先读主库门槛，从对应版本取文案，再核对一次版本；领取必须在同一事务锁住活动根行。没有缓存压测证据时，可直接用[同库方案](#lifecycle-global-quota)，链路更少。

1. **运营入口**：同一 MySQL 事务修改规则、启停及版本，已发量和会员账不重置。管理命令携带预期版本，防止迟到的旧命令覆盖新状态。
2. **活动详情**：按租户、活动和版本生成 Memcached 键，仅缓存文案。新请求不能凭旧键显示可领。回填后若主库已换版，丢弃此次响应；被重开时重新读新版本。示例使用 60 秒相对 TTL，只管缓存寿命，不是活动截止。两次核对之间用主库独立自动提交读，不能把一次长快照当最新状态。
3. **领取接口**：接收用户已看到的版本。按照[同库事务](#lifecycle-global-quota)先查同会员的成功回执，再校验启停、版本及配额。旧页返回刷新而非自动换版，重试原成功请求仍返回原券。页面检查是用户体验，最后一次读之后仍能发生停领，真正的防线是领取事务。

```sh
bash labs/memcached-coupon-expiry/verify.sh --mysql-lifecycle
```

2026-12-21 在托管 Linux x86_64、Python 3.12.16，用真实 Memcached 1.6.46（libevent 2.1.13）、MySQL 8.0.46 和 PyMySQL 1.1.2 联调。发行包在本轮目录校验，普通用户运行，需要 Bash、curl、编译工具、Python 和可访问的发行源；不需 Docker。该命令也跑原 Memcached TTL 和 SQLite 版本验证。结果：先发两张；停领后旧 v1 文案真实写回但本次页面被丢弃，旧请求不能新发；重开查出 v3 文案，两会员争最后一张只发一张，三份账仍为 3，原成功请求可回查。[验证代码](verify_cached_lifecycle.py)。未覆盖实际 API、自然截止或缓存中断、主从切换、多个读节点与生产性能。[Memcached 基础协议](https://docs.memcached.org/protocols/basic/)。

<a id="validity-lock-clock"></a>

## 固定截止与规则发布争锁：不能把取锁那条 SQL 的时间当受理时间

**解决什么问题？** 领取请求在固定截止前到达，但规则发布者持着活动行锁，等到它能真正检查时活动已截止。MySQL 的 UTC_TIMESTAMP(6) 在语句开始时取值，因此放在等锁的 SELECT 里，即使返回时锁已拿到，也可能是截止前的时间。

**怎么用？** 两个入口按同一锁顺序，先锁活动。领取读当前生效规则，并在获得相关锁后发独立的 SELECT UTC_TIMESTAMP(6)。按「受理时刻大于或等于固定截止就拒绝」判断并回滚；已成功的原请求先查原回执，不重新发券。若业务承诺按排队入口收到请求的时间算，需另外定义可信受理凭据和排队规则，不照搬此口径。持锁中途有数据库异常先回滚，不能当作售罄。

```sh
sh labs/mysql-coupon-claim-quota/verify.sh --validity
sh labs/mysql-coupon-claim-quota/verify.sh
```

2026-12-23，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46／InnoDB。编辑者持锁把活动 6 从远期截止改为三秒后，第三连接用 performance_schema 查到领券连接真的在等锁，并保持到数据库到达截止。结果：等锁那条语句取的时间早于新截止，独立语句取的时间不早于截止。用旧时钟的反例会发券（只在保存点内运行并回滚），正确路径拒发；活动已发、会员计数与领取凭据均未变。已有成功的固定券在截止瞬间重放仍是原回执。仅通过隔离单主库，不是生产调度、跨库发券、HTTP 响应机制或吞吐验证。

[验证代码](verify_validity.py) · [规则与发券快照](validity.sql) · [MySQL 日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [8.0.46 时间函数实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_timefunc.cc)。
