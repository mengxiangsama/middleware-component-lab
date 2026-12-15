# 邀请贡献榜翻页：有人新付款，下一页为什么少一个？

**解决什么问题？** 按本月贡献排名的邀请记录会随着付款变化。实时游标不能保证跨页一致；第三名超过第一页页尾后，原页看不到他，后页又跳过他。

**建议怎么使用？** 若产品承诺本次浏览不漏，首次加载选一个完整月榜版本，后续整次浏览固定月份、筛选及版本。允许实时变化的列表可不保存版本，但应刷新回首屏，不承诺跨页稳定。

| 方案 | 适用条件 | 实测 |
| --- | --- | --- |
| MySQL 预发布排名版本 | 需要跨请求一致；能接受发布到下次刷新之间的短延迟和版本空间 | [MySQL 8.0.46 例程](../../labs/mysql-invite-ranking/README.md) · [分页 SQL 与验证](../../labs/mysql-invite-ranking/ranking.py) |
| 实时排名 | 数据少或只看榜首，优先看到最新；翻页期间不承诺固定顺序 | 同一例程的实时负对照，确实漏过旧页没读到的一人 |
| 佣金发放按稳定业务键查流水 | 列表实际展示已发记录和未发摘要，不是按邀请贡献排序 | [发放列表独立场景](commission-settlement-replay.md)，不要把摘要规则套到邀请记录 |

从已确认支付读取整月金额与已保存佣金，在 MySQL 生成版本；列表接口经授权选择版本，按金额＋被邀请人 ID 排序，只在刷新重选已解析的北京时间月份。不跨 HTTP 请求持有 MySQL 事务。不应默默改原来页码接口；若改用游标，须定义兼容及过期行为。

```sh
sh labs/mysql-invite-ranking/verify.sh
```

合成数据已验证固定版本前后页、跨月、同额、已付筛选、版本可见性和隔离。实付排名未验证真实账本、支付渠道、接口签名、发布者并发和存储成本。按佣金排序的月消费名单另有[并发发布验证](#concurrent-spend-publication)。


<a id="monthly-spend-filter"></a>
## 月度邀请列表：消费 ¥0.99、佣金 ¥0，也算已消费

**解决什么问题？** 默认要看到全部绑定邀请对象，可切换本月「已消费／未消费」。佣金可能按笔向下舍入成零，不能拿佣金金额判断有没有消费，也不能把来源没齐时读不到的付款当作没有。

**建议怎么使用？** 在邀请列表查询服务中，MySQL 按授权邀请人和北京时间月份汇总商城＋抽盒的确认实付（整数分），用正实付标记已消费，只用已存佣金排展示顺序。必须先筛选再数总数及取页。同一请求的总数和结果用一条 SQL；允许实时变化时用这个版本，跨页也要固定时选[下文的消费列表快照](#pinned-monthly-spend)，别直接复用上面的「存在已付事件」字段。

[查询 SQL](../../labs/mysql-invite-ranking/consumption.sql) · [Python 绑定参数与实测](../../labs/mysql-invite-ranking/consumption.py) · [运行与边界](../../labs/mysql-invite-ranking/README.md#monthly-spend-filter)

真实 MySQL 8.0.46 隔离验证：99 分／0 佣金属于已消费，另一个人两来源合计 300 分；缺一个来源时 3 人待统计、0 人未消费，来源都齐后这 3 人才是未消费；已消费筛选两页的总数都为 3。无生产月报、身份鉴权或退款政策验证。


<a id="pinned-monthly-spend"></a>
## 月消费列表按佣金排序，翻页仍固定状态和总数

**解决什么问题？** 读完「已消费」第 1 页后，一名邀请对象补付，插到榜首，同时另一来源完成对账。用实时 `OFFSET` 就可能重复旧页的人，原有「待统计」标签也随之改变。

**建议怎么使用？** 小列表且浏览期间必须一致时，在 MySQL 将同一读视图的成员、已存佣金、实付状态及来源就绪一并发布；第 1 页返回已选版本，下一页绑定邀请人、月份、版本和筛选。显式刷新才换版本；切筛选回第一页，可沿用该版本。只要最新而不要求跨页固定时，使用[实时列表](#monthly-spend-filter)。

[MySQL 发布与翻页](../../labs/mysql-invite-ranking/consumption_snapshot.py) · [运行与边界](../../labs/mysql-invite-ranking/README.md#pinned-monthly-spend)。真实 MySQL 8.0.46 验证实时第 2 页会重复一人；旧版本仍只给剩下的 99 分／零佣金成员、总数 3，新版本显示新入榜、总数 4。已验未提交不可见、回滚、行数上限拒绝，本节为单发布者，多个发布任务需看[现行版检查](#concurrent-spend-publication)。未验证生产数据或大列表。

<a id="snapshot-retirement"></a>

## 浏览中的版本已回收，续页只能提示刷新

**建议**：旧版续页不存在时返回「列表版本不可用，请刷新」，不把页码原样移到新版，也不伪造空结果。用户刷新后从新版第一页开始。按授权范围读取，过期、无此版及越权版本都用同样反馈；合法空页仍是正常结果。回收须保护现行版，在同一事务处理确定可删的旧版头和明细。

[MySQL 提交前后实测](../../labs/mysql-invite-ranking/README.md#snapshot-retirement) · [查询与断言](../../labs/mysql-invite-ranking/consumption_snapshot.py)。运行 `sh labs/mysql-invite-ranking/verify.sh`。旧版第 2 页原为总数 3、成员 21；清理未提交和回滚仍可读，提交后提示刷新，新版首页显示 24、22、总数 4。没有接入实际 API、现行版保护或自动回收。

<a id="active-snapshot-retention"></a>

## 定时清理过期邀请榜，不能删仍给首页服务的版本

**建议**：在 MySQL 为每个邀请人和月份保存现行版指针。发布和清理先锁同一行；发布成功时标记旧版退役，清理重验候选不是现行版且已超过留存期才删。首页同条 SQL 选择指针和数据，旧页仍绑定原版，不跨版本续页。已有实时列表且不承诺跨页稳定时，不需要这套版本回收。

[接入、命令及实测](../../labs/mysql-invite-ranking/README.md#active-snapshot-retention) · [MySQL 事务](../../labs/mysql-invite-ranking/retention.py) · [表结构](../../labs/mysql-invite-ranking/retention.sql)。真实 MySQL 8.0.46 验证同范围争锁不删、切版回滚、十分钟逻辑截止点前后、清理回滚及现行空榜外键保护；没有接真实调度、API 或生产库。

<a id="concurrent-spend-publication"></a>

## 邀请月榜刚显示已消费，怎么发了更大的版号又变成待统计？

**若是新刷首页回退，先查发布事务。** 同一邀请人、同一月份的两个发布任务即使依次拿到了指针锁，后一个也可能复用早已建立的读视图。版号体现了生成顺序，无法证明付款数据更新。若只是停留在旧页，先看[固定消费页码](#pinned-monthly-spend)，旧页按原版显示是预期行为。

**建议**　对有[现行指针与保留窗口](#active-snapshot-retention)的小型月消费榜，调度时固定邀请人、月份和当时的现行版。调用 [publish_current](../../labs/mysql-invite-ranking/retention.py) 新开 MySQL 事务，先锁这一行并核对原版，再用一条查询汇总实付、已存佣金和来源就绪状态。整版切换后才提交。允许跨页变化时可直接查[实时消费名单](#monthly-spend-filter)，省去版本管理。

- 争锁收到 3572 时结束本次事务，按原期望版有限退避重试。前一方回滚可接续，已切版则收到 `VersionChanged`，先核对现行榜。不要把原期望改成最新版强行重发。
- 已经发布了错误版本时，核实付款和两路就绪记录后，按当前版本发起新任务重算，提示用户刷新。旧页在保留期内仍固定旧内容。仅凭现行指针无法认领一次提交断线的任务。需要核对发布归属时见[任务回执](#publication-receipt)。

从仓库根目录运行 `sh labs/mysql-invite-ranking/verify.sh`。2026-12-15 在 Mac ARM64、MySQL 8.0.46、PyMySQL 1.1.2 上[实测](../../labs/mysql-invite-ranking/publication.py)旧读视图把已消费 99 分回退到待统计，修复后新首页恢复 99 分、佣金 0 分，迟到重试未生成额外版本。[最小接入与输出](../../labs/mysql-invite-ranking/README.md#concurrent-spend-publication) · [启动脚本](../../labs/mysql-invite-ranking/verify.sh)。仅覆盖单库月消费榜，未验证跨库对账、实付贡献榜并发发布或实际调度。

<a id="publication-receipt"></a>

## 邀请消费榜提交时断线，怎么知道新版是不是这次任务发布的？

**解决什么业务问题？** 我们和另一名发布者从同一个旧版出发。即使新首页已经显示了预期金额，也无法据此判断哪次任务提交成功。旧页回收后还要能按任务对账。

**建议怎么使用？** 需要自动重试或确认发布归属时，给每次派发分配稳定任务号，由 MySQL 在同一事务写入任务回执并切版。只要防止迟到任务覆盖新榜，可用[期望版检查](#concurrent-spend-publication)，少维护回执。列表允许跨页变化时可用[实时查询](#monthly-spend-filter)。

1. 在[业务表](../../labs/mysql-invite-ranking/schema.sql)和[现行指针](../../labs/mysql-invite-ranking/retention.sql)上增加[发布回执](../../labs/mysql-invite-ranking/publication_receipt.sql)。调度端保存任务号、邀请人、月份和原期望版。调用 [publish_once](../../labs/mysql-invite-ranking/publication_receipt.py)，先[锁现行指针](../../labs/mysql-invite-ranking/retention.py)，核对已有回执。新任务才检查期望版、生成名单、切版和写回执。
2. 提交断线先用同模块的 `find_publication` 在主库读已提交回执。未查到时原事务可能仍在执行。按原请求有限退避重试，锁超时整笔回滚。同号改参或无回执且原版已变更时停止，不能认领别人的结果。回执独立留存，旧版回收后只能查到当时的版号，打开旧页仍要刷新。
3. 运行 `sh labs/mysql-invite-ranking/verify.sh`。见[启动脚本](../../labs/mysql-invite-ranking/verify.sh)、[月份计算与测试入口](../../labs/mysql-invite-ranking/ranking.py)、[断线与回收断言](../../labs/mysql-invite-ranking/verify_receipt.py)和[最小接入、配置与输出](../../labs/mysql-invite-ranking/README.md#publication-receipt)。

2026-12-15，单机 MySQL 8.0.46、PyMySQL 1.1.2 真实回环联调。提交前断开和回执写入失败均保住旧榜。发出 COMMIT 后未读应答，重试找回 99 分那一版。两版回收后三张回执仍在，新首页仍为 299 分。未验证网络丢包、主从切换或回执与榜单同时恢复到旧备份。
