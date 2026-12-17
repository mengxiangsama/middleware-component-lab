# 活动排行榜第五名同分，奖励名单选谁，重试会多出一批人吗？

**解决什么业务问题？** 活动发前五名奖励。前四名得分各不相同，会员 9 和 10 同为 100 分，并列第五。按榜单位置取五条，最后可能是 9。若运营承诺并列都入围，应有六份资格。若活动只有五席，先按已公布的同分规则选出一人。

**建议怎么使用？** 先约定分数、并列规则和可用名额。只展示榜单可以直接读有序集合。名单将交给发奖任务时，建议先核对已关闭的榜及其人数，确认候选和预算，再把同一期的入围资格一次写完。只在发布成功后交接下游。

| 条件 | 选择与取舍 |
| --- | --- |
| 第五名并列都入围 | 名次等于严格高分人数加一，9 和 10 都是第五。六人需要六个名额，只有五个就停止确认，交运营处理。 |
| 必须固定五席 | 示例按分数降序，同分时按数值 ID 降序，10 获得第五席。只在活动已约定这种规则时使用，其他规则需要对应的排序数据。 |
| 已有 Redis 或 Valkey，只要排名预览 | [Redis 固定榜](../../labs/redis-award-cutoff-ties/README.md)适合榜单不再变化时分两次读。[Valkey 只读脚本](../../labs/valkey-warehouse-leaderboard-ties/verify.py)可一次取全分界组。两个引擎都能运行下述脚本。 |
| 需要持久名单、预算检查和重试回执 | 选已有的一种引擎配合同机 SQLite。每期只接受一个决议，按原请求查结果。单机写入会串行，候选上限 100 人。 |

## 从运营预览到资格落库

1. 结榜服务提供租户、活动、期次、不可复用的冻结版本和独立的应到人数。预览接口调用[只读脚本](../../labs/valkey-warehouse-leaderboard-ties/cutoff.lua)，一次核对人数、找第 K 项分数、检查候选规模并读取所有不低于该分的会员。名额有限也要先取全并列组。
2. 在[确认服务](../../labs/valkey-warehouse-leaderboard-ties/award.py)中保留规则和候选。未提交时，缺榜、候选变动或超预算都不写资格。确认时在 SQLite 写锁内再查回执，保存本期唯一表头和逐人明细。并发同请求返回同一结果，换规则或版本不能重发一批。提交前失败用原请求重试，提交后即使榜单已删也能查回执。
3. 本例只生成入围名单。外部奖励仍需要逐人幂等和对账。按参与先后截取记录看[前后 N 次候选](draw-window-candidates.md)，固定浏览版本看[邀请榜翻页](invite-contribution-ranking.md)，补发积分看[资格和流水对账](loyalty-grant-reconciliation.md)。

## 运行与证据

从仓库根目录执行与现有引擎对应的一条命令。需 Python 3.11+（含 SQLite）、curl、tar、make 和 C 编译工具链。[脚本](../../labs/valkey-warehouse-leaderboard-ties/verify.sh)校验源码、构建并启动独立回环实例，无需本机已有服务。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
sh labs/valkey-warehouse-leaderboard-ties/verify.sh valkey
```

2026-12-18，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。Redis 7.4.12 与 SQLite、Valkey 8.1.12 与 SQLite 分别实测通过。[Redis 原例](../../labs/redis-award-cutoff-ties/verify.py)与 Valkey 原例均回归。[联调断言](../../labs/valkey-warehouse-leaderboard-ties/verify_award.py)核对固定五席和并列六人，首行后退出为 0 份表头、0 条资格，提交后退出重放仍为 1 份表头、6 条资格。见[查账命令、关键输出和限制](../../labs/valkey-warehouse-leaderboard-ties/README.md#award-confirmation)。未验证实际封榜、审批、外部发奖、多机写入或集群故障。
