# 钱包余额加背包价值超过门槛，兑换时不要选错人

**解决什么问题？** 用户把等值的背包物品兑成余额，合计没有变化。余额和物品若从不同状态取数，严格大于 5000 的人群会出现误纳入或误排除。

**怎么用？** 同库两腿可原子提交时，用一次 MySQL 一致性读合计。必须拆查时，同一连接上的短只读一致性事务可以保持同视图。但若两腿本来分别提交，先改成同事务，或基于已完整的业务检查点发布，不能只提高读取隔离级别。

| 方案 | 适用条件与取舍 | 证据 |
| --- | --- | --- |
| 同事务写入＋一条 InnoDB 聚合查询 | 钱包和物品同库，满足完整且相同的价值口径；优先采用 | [可运行 SQL 与会话实测](../../labs/mysql-wallet-bag-segment/README.md) |
| 同事务写入＋同连接短 RR 读事务 | Mapper 必须拆读，且业务两边本就一起提交；请求结束即释放快照 | [同例拆读对照](../../labs/mysql-wallet-bag-segment/README.md) |
| 分开提交时仅发布经验证完成的版本 | 跨库或异步投影；要有共同进度、稳定转换键与完整性证明 | [MySQL 独立提交＋成对报表发布](../../labs/mysql-wallet-bag-segment/README.md#paired-publication)，不是跨库/CDC 联调 |

报表拿可用余额和仍具备可兑换资格的物品价值，合并同一用户所有贡献；等于 5000 不算入选。只在钱包或背包一侧的人也参与。和[取消原交易后只返一次](wallet-redemption-reversal.md)不同，这是看哪一版数据的报表口径，不修改钱包，也不判断某笔撤销金额。

<a id="paired-publication"></a>

## 两边确实分开提交，发布完成版本而不是实时拼读

**怎么用？** 用同一笔兑换和每会员的连续序号核对两边，先齐的后笔不跨过前笔；报表一次发布余额、背包和序号。没齐先给旧版并标记进度，冲突保留待对账，不用于实时扣款。可原子写同库时，仍优先用一条聚合查询。

[示例命令和 MySQL 8.0.46 结果](../../labs/mysql-wallet-bag-segment/README.md#paired-publication) · [成对发布事务](../../labs/mysql-wallet-bag-segment/publish_pair.py)：源合计短暂 5600，报表保持 5000 不误入选；两边齐后按序发布。另验真实发布者争锁、重投、回滚和冲突。本轮仅同实例独立提交的合成事实，不是实际跨库、生产余额、兑换 API 或 BI。

<a id="historical-conflict"></a>

## 已发布的兑换迟到冲突，先把会员标成待核查

同号同边金额变了，停止把这一位会员用于新名单，同时保留已发布值作审计。用 `NULL` 表示待核查，不与未达门槛合并；只出可信入选，另列待核查数量。已齐的后续兑换也暂不推进，原内容重送不解除。若业务要求任何疑点立刻阻止整份导出，可用待核查计数作为全局发布门禁，但本例只验会员级隔离。

[MySQL 运行与实测](../../labs/mysql-wallet-bag-segment/README.md#historical-conflict) · [表结构](../../labs/mysql-wallet-bag-segment/publication.sql) · [接收、冻结与读查询](../../labs/mysql-wallet-bag-segment/publish_pair.py) · [真实争锁验证](../../labs/mysql-wallet-bag-segment/verify_publication.py)：5100 从可信入选变待核查，另一个会员不受影响。不改原账，未实现重新审核、补发名单或 BI 接入。
