# MySQL 邀请贡献榜：有人从第 3 升到第 2，继续翻页别漏人

**解决什么业务问题？** 「邀请记录」按本月已支付金额从高到低排。用户已经看完第一页，另一人刚支付并超过旧页尾。即便按金额和被邀请人 ID 做实时游标，第二页也可能永远看不到这笔新排名。

**建议怎么使用？** 若要求本次浏览不漏不重，第一页选择已发布的月榜版本，后续固定版本、用户、月份和筛选；查列表不必跨请求锁住支付或持有事务。若业务要实时变化且不要求贯穿多页一致，标注实时并在刷新时回第一页。不要直接照搬[佣金发放记录](../mysql-commission-settlement/README.md#grant-page)的稳定结算日期游标。

## 在订单和列表服务中怎么接

1. 用已确认、稳定交易号的支付记录作为汇总输入。商城与抽盒使用来源加交易号避免冲突；这里按实付金额排名，佣金金额是之前按每笔规则保存的整数分。已付筛选用是否有确认支付事件，不等同于佣金大于零；实际退款、零元单或其他状态须按产品定义。
2. 北京月边界转换成 UTC 半开区间；月份选择发生在请求入口。MySQL 用 [建表](schema.sql) 的版本头与版本明细。发布者在同库短事务里写版本头，再用一条聚合 INSERT SELECT 写完整成员、已付状态、月支出、已存佣金，一起提交。单个邀请人和月份的发布按序执行；任务退出不留半版。旧版本会保留一段可浏览时间，过期需重新从第 1 页开始。示例不实现发布者分布式互斥、清理或过期策略。
3. [列表代码](ranking.py)按版本内 `spent_cent DESC, invitee DESC` 翻页。游标必须绑定登录身份、已选月份、是否已付、版本和页尾金额/ID；线上应由服务端签名或保存，不能信任客户端自造的游标，当前例程只演示 scope 校验。已有 pageNum/pageSize 若需要跳页，可在同一固定版本按编号翻页；这只是选型，没有修改既有 API，也未实测编号分页性能。总数如需展示，应在同版本且同筛选内数邀请人，不混用发放列表的总数。

```sh
sh labs/mysql-invite-ranking/verify.sh
```

非 root Linux x86_64、Python 3/pip、curl、dpkg-deb、sha256sum。脚本拉取校验固定 MySQL，回环 TLS，无 Docker。2026-12-10 托管 Debian 13 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB，真实 SQL 验证：

- A ¥12、B ¥10、C ¥9、D ¥8，E 未付；只看已付时第一页 A/B。
- C 增付 ¥2，E 首付 ¥1。实时按旧页尾找下一页得到 D/E，漏 C；固定旧版得到 C/D，旧版未付筛选仍有 E。刷新到新版得到 A/C/B/D/E。
- 同金额按 ID 严格区分；北京月切换时仍可续查已选旧月，刷新后才读新月；使用其他邀请人、月份、筛选或版本的游标会拒绝。未提交和回滚版本对其他连接不可见。
- A 由商城 699 分与抽盒 501 分组成，已存佣金 6+5=11 分；不是把合计重新乘 1% 得 12 分。仅核对示例口径，非真实费率或退款业务。

实付排名未接生产 API、账本、支付渠道或 BI，未验证并行发布者、旧版本保留、授权实现和大榜性能。按佣金排序的月消费榜另有[并发发布验证](#concurrent-spend-publication)。[MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [降序索引](https://dev.mysql.com/doc/refman/8.0/en/descending-indexes.html)。


<a id="monthly-spend-filter"></a>
## 另一种列表：按实付筛选、按已存佣金排序

**解决什么问题？** 用户付了 ¥0.99，却因为每笔佣金舍入后是 ¥0 被误放进「未消费」。总数也要跟所选标签走，而不是整张邀请表的行数。

**建议怎么使用？** 直接在邀请列表 Mapper 接入 [消费查询](consumption.sql)，从登录态取邀请人、固定一次请求的北京月份，绑定 [调用参数](consumption.py)。返回状态、金额、已存佣金及过滤总数；默认不过滤，保留所有绑定对象。正实付用 `SPENT`；没有正实付且两个来源均已对齐才是 `UNSPENT`；其他是 `PENDING`。有确认实付但来源未齐时仍是已消费，金额和排名只是当前已知值。

- [建表](schema.sql)：邀请关系驱动一次聚合。两个互不重复的渠道先统一为确认支付事件；渠道内用稳定交易号去重，不按金额去重。如果两个渠道会重复上报同一实付，须先做[来源对账](../../docs/scenarios/daily-sales-day-boundary.md#payment-source-reconciliation)。同库读取本月付款和覆盖标记；上线时仅当同一邀请人、自然月、渠道已对账，且数据对读者可见后，才写完成标记。示例不实现何时宣布完成；未关月或回填中的范围不能伪造标记。如果改为月内截至某时刻，必须让输入与覆盖标记共享确定的截止时点。
- [查询](consumption.sql)：按北京时间月初与下月月初转换成 UTC 的半开区间取支付。先按被邀请人汇总和分类；筛选后计算总数，再按已存佣金降序和被邀请人 ID 降序取页。本表同一邀请人内 ID 唯一；有重绑历史的模型应先定义纳入哪段关系，排序用稳定唯一键。结果页为空时仍返回总数，Python 不把空占位当成员。同一读取语句让一页内的列表和总数采用相同口径，不保证多次 HTTP 翻页不变。
- 示例中的零元确认单没有正实付，所以不算消费；真实赠送单、全退与部分退款、关系变更的归属规则须由产品明确。不要重算费率，也不要把结果当作待发、已发或可提现。若跨页必须一致，另将消费状态、金额和排序一起封版；原固定实付月榜的排序和 `paid` 定义不同，可改用[下文新口径的小列表封版例程](#pinned-monthly-spend)。

运行同一个 `sh labs/mysql-invite-ranking/verify.sh`。2026-12-12 OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。新增断言：商城与抽盒同交易号不丢独立支付；99 分及 90 分都为已消费、佣金零；两笔汇总 300 分且佣金 3 分；零元与月外记录不制造消费；另一邀请人的完成标记不代用。两个来源从一个已齐到都齐，3 人从待统计转未消费，已消费两页和越尾空页均报总数 3，默认 6 人。原固定版本案例也回归通过。未验证真实订单源、覆盖标记发布作业、退款、接口鉴权、跨请求一致性或大榜性能。

[MySQL CTE](https://dev.mysql.com/doc/refman/8.0/en/with.html) · [聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html) · [InnoDB 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)


<a id="pinned-monthly-spend"></a>
## 消费列表需要固定页码：连金额、标签和总数一起封版

**解决什么问题？** 按佣金倒排和筛选「已消费」时，新付款插入前页会让实时第 2 页重复上一页，而且来源补齐会改变「待统计」和「未消费」的人数。单个查询保证一页内部一致，不保证多次请求的数据相同。

**建议怎么使用？** 小列表需要页码跳转且能接受稍旧数据时，由独立发布作业调用 [封版代码](consumption_snapshot.py)；用户接口从服务器已发布版本中选一个，后续固定 `inviter + month + version + status`。切换标签回第 1 页；主动刷新才选新版。只看最新并能接受翻页漂移时继续用实时 SQL，别让浏览事务跨 HTTP 请求。

1. [建表](schema.sql)：`spend_snapshot` 存授权域、月份和来源状态，`spend_snapshot_row` 存该版按邀请对象唯一的实付、佣金及三态。复用[实时查询](consumption.sql)一次读取所有绑定对象及来源标记，不按当前过滤条件发布。例程内存最多接收 1000 行；更多不截断、不发布。即便是小表也要确认后台调度频率和索引开销；该限制不是实时大榜的扫描上限。
2. `publish` 用 InnoDB 事务写入一版头和明细，全部成功才返回版本；读接口通过有归属的版头同一条查询统计和分页。已发布版本不回写。未知或越权版本拒绝，空列表和越尾页仍返回真实总数。例程不自动选择「最新」、不调度生产任务；上线前需明确发布并发顺序、现行版指针、保留期、自动清理及版本过期反馈，不能把自增 ID 当并发提交顺序。
3. 同一版本按 `credit_cent DESC, invitee DESC` 固定页大小和页码；状态筛选后再算总数。不要从客户端提供的邀请人字段推断授权，也不要把这张榜当佣金发放/提现。冻结已看到的数据不等于阻止源端写入，待统计需要刷新才能转态。

运行 `sh labs/mysql-invite-ranking/verify.sh`。2026-12-12 托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB TLS。旧版已消费第 1 页为 22、26；另一人补付 999 分、佣金 9 分后，实时第 2 页重复 26，固定旧版第 2 页只有 21（99 分、佣金 0），总数仍 3。刷新新版首屏为 24、22，总数 4，待统计清零、未消费剩 2。真实第二连接读不到未提交和回滚版本；超上限拒绝且不留版头；区分越权、空有效版与越尾页。无真实接口授权、源认证作业、并发发布、清理策略、生产订单或大榜测试。

[MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

<a id="snapshot-retirement"></a>

## 固定版已清理，续页提示刷新，不悄悄改用新版

**解决什么问题？** 用户读完月消费名单第一页后放了一会儿，旧版被回收。这时把旧版第 2 页换成新版第 2 页，或返回成功但总数为 0，都会误导用户。

**怎么用？** 列表服务从登录态取邀请人，续页用原月、原版、原筛选；先按授权范围核对版头，版头与总数、行在同一条查询。遇到 `SnapshotUnavailable` 返回统一的「该列表版本不可用，请刷新」，对过期、找不到和其他邀请人的版本不作区分，不泄露其存在。合法版本的空筛选与越尾页仍按实际总数返回。只有用户刷新才重选当前版、从第 1 页开始；不要拼接新旧两版。

清理方只处理已确定不再服务的版；按租户、月份和确切版本在同一事务删除明细及版头（当前表有外键）。先确定现行版如何保护和保留期长短，不能通过收到陌生版号而触发清理。这里仅测受控旧版删除及读取，不实现保留策略、自动回收或并发发布。

运行 `sh labs/mysql-invite-ranking/verify.sh`；依赖沿用本例的 Linux x86_64、非 root、Python/PyMySQL、curl 与 dpkg-deb。[验证与查询](consumption_snapshot.py)使用 MySQL 8.0.46/InnoDB 回环 TLS。2026-12-14 在托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2 上实测：删除明细或头尚未提交（及整体回滚）时，独立页请求仍读到旧版总数 3、唯一成员 21；提交后旧版续页报告不可用，明确刷新才看到新版首页 24、22、总数 4。错误邀请人或月份同样不可用，合法版本空筛选仍可成功。未测真实 HTTP、自动清理、跨库或生产规模。[MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)

<a id="active-snapshot-retention"></a>

## 邀请榜留存到期，不让清理任务删掉现行榜

**解决什么问题？** 回收任务先扫描到一个版本号，发布任务可能仍在切版。按版本创建时间或过期名单直接删，可能先删掉仍给首页服务的版本。切版后也要给旧页一个短续读窗口。

**建议怎么使用？** 同库 MySQL 8.0/InnoDB 给每个「授权邀请人 × 月份」预建一行现行指针。小榜发布和回收锁同一行。多个任务同时发布时，按[独立事务与期望版检查](#concurrent-spend-publication)接入。发布在一笔事务里建完整明细、移动指针、标旧版退役；回收拿锁后重新检查候选归属、当前指针和退役时刻，才在同一事务删旧明细与头。组合外键还会阻止误删被指针引用的空榜头。不要让清理任务走无锁脚本：外键单独挡不住只删现行明细。若只要榜首最新而不承诺跨页稳定，可以用实时查询，不必维护历史版本。

1. 在原有消费榜头和明细上应用 [DDL](retention.sql)。已有线上榜须先据已发布版本初始化指针、核对明细，再统一切换所有发布者和清理者；不要把未初始化误作无榜。
2. 首页单条 SQL 选现行版和页数据，连版本一起返回；续页按授权范围查原版，找不到才提示刷新。清理作业按退役时间找候选，以 [事务示例](retention.py) 重验并删除。抢锁返回 `3572` 不删，留下一轮重扫；不要把该错误当作已删除。
3. 运行：
   ```sh
   sh labs/mysql-invite-ranking/verify.sh
   ```
   Linux x86_64、Python 3、PyMySQL（版本见共享 [requirements.txt](../mysql-commission-settlement/requirements.txt)）。脚本启动隔离 MySQL 8.0.46，启用 TLS，不接已有或生产实例。

2026-12-15：实际使用不同 SQL 连接。发布尚未提交时首页仍见原版，同范围清理获 3572，而不同范围可核对。发布回滚不切指针也不退役；成功切版后，旧第 2 页有 2 条、总数 5，距退役满 10 分钟差 1 微秒仍可续读。满 10 分钟的删除在提交前与回滚后都不影响独立连接读旧页；提交后旧页不可用，刷新回新版首页。直接删现行空榜头得 1451。旧版明细清零，重复删除返回不存在。

窗口从事务内记录的退役时刻算，边界测试用注入 UTC 时钟，没有真的等 10 分钟。若要保证从**发布对外可见**起满 10 分钟，应按可见时间建立保留承诺，或在有提交延迟上界时增加安全余量。未验实际回收调度、迁移、长事务、大榜分批、API 鉴权或主从延迟。

[MySQL 锁定读官方文档](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)

<a id="concurrent-spend-publication"></a>

## 同一份邀请消费月榜有两个发布任务，怎样防止已消费变回待统计？

**问题**　两个任务都能拿到锁，首页仍可能显示旧付款数据。例子里任务 A 在 `REPEATABLE READ` 事务中先读到 0 笔付款。任务 B 随后提交 99 分实付、0 分佣金及两路就绪记录，并发布已消费名单。A 的锁定读能取到 B 的现行版，但普通汇总查询仍沿用付款前的读视图。若 A 把刚锁到的版号当成自己的发布依据，更新后的首页就会显示 0 分、待统计。

**建议**　给每次发布单独开事务，锁住邀请人和月份后先核对派发时固定的期望版，再查来源。小名单可在一笔事务里完成。只要求即时数据的页面用[实时筛选](#monthly-spend-filter)即可。这里用 [月消费榜](#pinned-monthly-spend) 的状态和佣金排序，不影响按实付排序的 [ranking.py](ranking.py) 或佣金结算。

### 项目接入

1. 沿用 [基础表](schema.sql) 与 [现行指针](retention.sql)。按授权邀请人和北京时间月初预建 `spend_current`。任务派发时保存范围和当时的版号，重试必须带回原值。首次发布要求指针行存在且值为 SQL NULL。缺行应停止并核对初始化。
2. 调用 [retention.publish_current](retention.py)。它用独立 PyMySQL 连接给下一笔事务设置 `READ COMMITTED`，按主键 `FOR UPDATE NOWAIT` 锁住指针，再比对期望版。切勿复用调用方的长事务或把锁到的值临时填回期望版。以下为示例内的调用方式，`cfg` 来自隔离实例，`bounds` 由 [ranking.py](ranking.py) 传入。
   ```python
   from retention import publish_current

   version = publish_current(cfg, (inviter, month), bounds, expected_version=scheduled_version)
   ```
3. [stage](consumption_snapshot.py) 在锁内以[一条普通查询](consumption.sql)统计成员、实付、佣金和两路就绪。沿用最多 1000 人限制。写入版头、明细，切换指针并标记旧版退役，提交成功后才返回版号。首页按指针读，续页按原版读。其他写入者和清理者须遵守同一行锁协议。

| 遇到的结果 | 处理方式 | 核对点 |
| --- | --- | --- |
| 指针锁忙，错误 3572 | 退出本次事务，按原期望版有界退避。不要跳过锁后继续写 | 对方回滚后可按原版再试，对方提交后应拒绝旧任务 |
| `VersionChanged` | 停止旧任务并重查，不自动换期望版。首次请求的 `None` 只匹配空指针 | 未多建版头、未改原版退役时间、首页仍为已发布结果 |
| 已有错误版本 | 先查实付款和来源，再针对错误版本明确派发一次重算 | 新首页恢复已消费，旧页仍按旧版展示，提示刷新 |
| 提交应答丢失 | 先对账，不能因重试被拒绝就宣称之前已成功 | 原入口没有回执。要确认具体任务，改用[带任务回执的发布入口](#publication-receipt) |

### 运行与核对

在仓库根目录用非 root 账号运行。Mac ARM64 需 Python 3.10+、pip、curl、tar、shasum 和下载网络。[脚本](verify.sh) 复用[官方包校验与解包](../mysql-commission-settlement/mysql-macos-env.sh)和[隔离实例](../mysql-commission-settlement/verify.py)，仅监听回环随机端口，使用临时库与 TLS。脚本在自身进程里清除 `PYTHONOPTIMIZE`，避免跳过验证断言。Linux x86_64 分支仍使用原脚本，本节未在 Linux 重测。

```sh
sh labs/mysql-invite-ranking/verify.sh
```

2026-12-15，macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。[多连接断言](publication.py)在第一笔发布事务提交或回滚前发起第二笔，用独立连接读取首页、旧页及版本表。以下为关键输出，首行是故意复用旧事务的反例。

```text
PASS control: reused RR sees current head but 0 payments, newer version SPENT -> PENDING
PASS repair: NOWAIT 3572, winner committed SPENT 99/0, old retry rejected, old page unchanged
PASS contention: NOWAIT 3572, other inviter published, rollback kept original, retry SPENT
PASS stale retry: prior ID and NULL rejected, 2 versions intact, pinned PENDING, current SPENT 99/0
```

- 邀请人 4 的付款行始终保留。错误发布后重算，提交前首页仍为待统计，提交后恢复已消费 99 分、佣金 0 分。抢锁失败的一方再用原版号提交会被拒绝。
- 邀请人 5 的首个发布者回滚后，原版没有退役，也没有残留草稿。调用方旧事务仍只读到 0 笔付款，新连接重试能读到 99 分。旧版号和首次发布两种迟到请求都未改变两版内容。持锁期间邀请人 6 可正常发布。

这里验证同一 MySQL 实例上的事务交错。指针锁不锁住全部付款，汇总查询开始后新提交的付款要等下次发布。这一组未验证任务回执、源数据本身倒退、真实对账完成协议、主从延迟、大榜分段或分布式调度。旧页回收规则见[退役留存](#active-snapshot-retention)。

[MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [事务隔离级别](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html) · [锁定读与 NOWAIT](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [8.0.46 官方测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/skip_locked_nowait.test) · [返回场景](../../docs/scenarios/invite-contribution-ranking.md#concurrent-spend-publication)

<a id="publication-receipt"></a>

## 邀请消费榜发布时断线，怎样确认哪个任务发了这一版？

**解决什么业务问题？** 两个任务都想替换同一个旧版。任务 B 提交时断线，刷新首页已经能看到 99 分。可能是 B 成功了，也可能是另一任务先发了相同的内容。再发布一次可能生成多余的快照，甚至扰动旧页的留存时间。

**建议怎么使用？** 需要按任务对账或自动重试时，把原始请求和结果版号写在切版的同一个 InnoDB 事务里。任务重试查原回执，首页另查现行指针。只关心首页防回退、失败后能人工核实时，可以保留[仅校验期望版](#concurrent-spend-publication)的入口，少维护一张表。允许翻页内容变化时直接查[实时名单](#monthly-spend-filter)。

### 在发布任务和对账服务中接入

1. 复用 [schema.sql](schema.sql)、[retention.sql](retention.sql) 和每个邀请人、月份预建的 `spend_current` 行，再执行 [publication_receipt.sql](publication_receipt.sql)。回执按全局任务号做主键，结果版号唯一。独立保存回执，不给它建立指向可回收快照的外键。限制更新和删除权限，保留时间至少覆盖所有重试与审计窗口。禁止复用已分配的任务号和版号。
2. 调度端先持久化唯一任务号、授权邀请人、北京时间月份首日和派发时的现行版号，首次发布用 `None`。任务号限 1 至 64 个 ASCII 字母、数字或 `_.:-`，区分大小写。重试从原请求读取四项，不能现场改成最新期望版。示例固定使用 [bounds](ranking.py) 和[月消费统计规则](consumption.sql)。若引入筛选、租户或规则版本等可变参数，一起纳入请求核对。
3. 在原发布入口改调 [publish_once](publication_receipt.py)。单独建立连接到同一可写库，开启 `READ COMMITTED` 事务，按[原锁顺序](retention.py)先锁指针，**先查回执，再比较期望版**。有匹配回执直接返回历史版号，不重算、不改指针。否则检查期望版，生成最多 1000 人的[完整名单](consumption_snapshot.py)，切换指针、标记旧版退役、插入回执，一起提交。旧任务若从未写过回执，不能事后根据版号补认。
4. 断线后丢弃原连接。用 [find_publication](publication_receipt.py) 在主库新开只读 `READ COMMITTED` 事务核对，即使连接默认允许脏读也不接受未提交记录。查到的结果表示该任务已提交过。还要看当前版时调用 `first_page`，旧页回收后提示刷新。两次查询之间允许新的发布。

```python
from datetime import date
from ranking import bounds
from publication_receipt import find_publication, publish_once

# cfg 为受控的 PyMySQL 连接参数，下面是一份已持久化的首次发布请求。
scope = (7, date(2026, 12, 1))
request = dict(task_id="job-a", expected_version=None)
result = publish_once(cfg, scope, bounds, **request)
# 也可由独立的恢复任务执行下面一行，无需拿到上一步的返回值。
version = find_publication(cfg, scope, **request)
```

| 遇到的结果 | 怎样处理 |
| --- | --- |
| 查不到回执 | 可能原事务仍在进行。若允许重新尝试，用原参数有限退避后再调 `publish_once`。没有成功记录且期望版仍相同时，会从当时可见的最新来源重新计算 |
| 3572、1205 或死锁 | 放弃本次事务，整笔回滚，换连接核实后再重试。锁等待超时默认可能只回滚一条语句 |
| `VersionChanged` | 没有匹配回执且原版已被替换。核对其他任务，禁止将现行版记到本任务名下 |
| `TaskConflict` 或唯一键冲突 | 同号改参立即拒绝。若并发写入报 1062，先整笔回滚再按原请求核对，不把重复键当成功。无法核实则转人工 |
| 原任务已成功，后来又发布或回收 | 返回历史版号和 `replayed=True`，首页继续服务较新版。回执不包含旧榜内容，不能据它重建旧页 |

### 运行与核对

用非 root 用户在仓库根目录执行，Mac arm64 需 Python 3.10+、pip、curl、tar、shasum 与下载网络。[脚本](verify.sh)校验 MySQL 发行包，启动隔离回环 TLS 实例，加载合成数据并自动清理。核对退出码 0 和下列输出。

```sh
sh labs/mysql-invite-ranking/verify.sh
```

2026-12-15，macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。[故障注入与独立读库断言](verify_receipt.py)对照首页、旧页、指针、退役时间和回执。

```text
PASS isolation: READ UNCOMMITTED saw draft receipt, read-only READ COMMITTED found none
PASS before COMMIT: invisible draft, retry busy 3572, disconnect left original and one receipt
PASS receipt rejected: 1644, no draft, no pointer change, original not retired
PASS cross-scope collision: 1205 on pending job-b, other head empty, no orphan rows
PASS unread COMMIT: observer saw SPENT 99/0, job-b replay returned its version, two snapshots
PASS attribution: competing job has no receipt, stale attempt refused, changed scope/head rejected
PASS superseded: job-b still owns 99/0, job-c serves 299/2, retirement times unchanged
PASS collected: two old pages unavailable, three receipts intact, one current 299/2 snapshot
```

- 任务 A 发布待统计。成员 71 新增 99 分实付、0 佣金后，任务 B 先在提交前断开，再单独注入回执写入错误。两次都只保留 A。另一个邀请人误用在途的 B 任务号时，等待超时，整笔回滚。
- 成功路径只在测试里使用驱动私有方法发送 COMMIT，由独立连接确认 B 的回执和 99 分首页已经可见，原连接不读取应答就关闭。业务入口正常调用驱动提交。此处验证了提交已生效而客户端没读应答，未制造网络丢包或在写盘中途停机。
- 任务 C 发出 299 分、佣金 2 分的新榜。用逻辑截止时间[回收](#active-snapshot-retention) A 和 B 后，只留一份可读快照，三张回执都在。重试 A、B 均能查到原版号。未测同号并发报 1062、回执清理、真实调度与鉴权、数据库灾备或旧备份覆盖。测试对象是按佣金排序的月消费名单。

官方资料与示例见 [MySQL 8.0.46](https://dev.mysql.com/doc/relnotes/mysql/8.0/en/news-8-0-46.html) · [只读事务与隔离级别](https://dev.mysql.com/doc/refman/8.0/en/set-transaction.html) · [一致读与脏读](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [错误回滚范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [NOWAIT 官方测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/skip_locked_nowait.test) · [PyMySQL 1.1.2 提交与关闭实现](https://github.com/PyMySQL/PyMySQL/blob/v1.1.2/pymysql/connections.py) · [驱动事务示例](https://github.com/PyMySQL/PyMySQL/blob/v1.1.2/docs/source/user/examples.rst)。返回[业务选型](../../docs/scenarios/invite-contribution-ranking.md#publication-receipt)。
