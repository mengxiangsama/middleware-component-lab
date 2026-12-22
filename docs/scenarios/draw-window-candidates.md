# 按前后 N 次活动记录生成去重候选清单

**解决什么问题？** 活动按前 N 次或后 N 次有效记录确定候选，但同一个人可参加多次，传输也可能重复。先取 N 人、或者按次数给多个名额，都和「窗口以内每人一条资格」不同。

**建议怎么使用？** 事件先按权威业务序号和 ID 幂等入库；确认闭轮边界与记录齐全后锁定清单来源。大编号、历史导入或参与人争议先做[整轮身份核对](#verified-window)。有撤销时先确认[是否按有效次数递补](#cancelled-window)。取前 N 或后 N 条有效记录，再按成员去重。候选名单和决定获奖、发放各自独立；若规则只针对最后一次参与的成员，不走每人候选名单。

| 方案 | 适用条件与证据 |
| --- | --- |
| MySQL 封版后先取窗口、再按人分组 | 已有可核对的单轮序号与最终边界，需可重复验算。[示例和证据](../../labs/mysql-draw-window-candidates/README.md) · [代码](../../labs/mysql-draw-window-candidates/verify_candidates.py) |
| MySQL 按完整撤销清单封版 | 活动允许递补时先排除撤销。只固定原始位置的活动见[两种规则的结果对照](#cancelled-window)。 |
| 使用明确的闭轮流水人工核对 | 没有可靠来源或需要复核少量异常时，不按到达时序猜名单。无人工流程实测。 |

运行 `sh labs/mysql-draw-window-candidates/verify.sh`。2026-12-14 在 Linux 上用 MySQL 8.0.46 实测，D、A、A、A、B 后四次候选是 A/B 各一份，前四次是 A/D；B 的重投不改变结果，缺事件不封版。未验证实际活动、运气概率、奖品发放或生产规模。

<a id="cancelled-window"></a>

## 活动最后三次参与有一笔撤销，要让前面的人补进来吗？

**解决什么业务问题？** 按权威参与序号依次是 D、E、A、A、B，B 的参与被撤销。只展示 A 还是展示 A 和 E，取决于活动承诺的是三个原始位置还是三次有效参与。

**建议怎么使用？** 若规则是「最后三次有效参与，每人最多一份资格」，先排除撤销，再取 E、A、A，最后按成员去重得到 A 和 E。若规则固定最后三个原始位置且不递补，先取 A、A、B 再排除 B，只保留 A。规则不清先确认是否递补，不能拿前后 N 位不同成员替代 N 次参与。

1. 消费端保留所有原始流水。[建表](../../labs/mysql-draw-window-candidates/schema.sql)按轮次和原始序号关联撤销。权威来源须给出包含撤销的最终原始序号和完整撤销清单。缺原事件仍须补齐。确认没有撤销才传 `cancelled=()`。
2. [闭轮与查询](../../labs/mysql-draw-window-candidates/verify_candidates.py)按轮次加锁，核对每笔撤销的序号、事件 ID 和成员，再将清单与最终序号一起提交。相同清单换序可重试，同数不同内容要核对。候选查询返回 `None` 表示未封版，`()` 才是已封版但无候选。
3. 在仓库根运行 `sh labs/mysql-draw-window-candidates/verify.sh --cancelled`。见[运行入口](../../labs/mysql-draw-window-candidates/verify.sh)、[依赖、接入片段和结果核对](../../labs/mysql-draw-window-candidates/README.md#cancelled-window)及[并发与回滚断言](../../labs/mysql-draw-window-candidates/verify_cancelled.py)。本轮 Mac 直接下载超时，使用同版预取包通过。

2026-12-17，macOS arm64、MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2。实测前后窗口递补、同一人只撤一次、全撤销、缺序和重复投递。竞争时第一笔事务提交，第二份冲突清单被拒绝。第一笔回滚，第二份可单独生效。仅使用合成输入。未接真实活动，未验证上游清单是否完整或如何在发奖后追回奖品。

<a id="verified-window"></a>

## 次数和参与人都对，为什么名单仍会给错会员？

**解决什么业务问题？** 会员号 9007199254740993 经过浮点转换后可能变成相邻会员号。即使没有精度问题，两个事件互换成员，轮内总数和人员集合也都不变。只查序号齐全无法发现这种错位。

**建议怎么使用？** 遇到历史导入、同号冲突或多来源时，要求独立的全轮原始明细和完整撤销清单，使用 [verified_window](../../labs/mysql-draw-window-candidates/verify_candidates.py) 在一个事务里核对、封版并读取。已封轮也重查。小轮次适合这样逐笔比对。若所有来源都已独立保证身份正确，可沿用上面的基础路径，省去整轮比对。

- 从源头用精确整数或规范十进制字符串传递轮次、会员号，拒收浮点和布尔值。核对每个原始序号对应的事件号和会员，之后再排除撤销、截取有效次数、按人去重。缺流水补原事件，错账暂停。提交结果不明要带原清单重试，不能直接发布旧库的候选结果。
- 仓库根运行 `sh labs/mysql-draw-window-candidates/verify.sh --docker`。需要本地 Docker Unix socket、已有 MySQL 8.4 镜像、非 root 用户和 Python 3.12 或 3.13。见[接入、SQL 和实测](../../labs/mysql-draw-window-candidates/README.md#verified-window)、[隔离入口](../../labs/mysql-draw-window-candidates/verify_docker.py)、[新表约束](../../labs/mysql-draw-window-candidates/schema.sql)和[身份、回滚及锁等待断言](../../labs/mysql-draw-window-candidates/verify_identity.py)。
- 2026-12-22，macOS arm64、MySQL 8.4.13 / InnoDB、PyMySQL 1.1.2。两个相邻大编号各保留一份资格。序号与成员错位、未封轮遗留撤销、历史归属错误均不给名单。最后一笔提交前不提前发布。未验证真实闭轮凭证、历史迁移或已发奖励追回。
