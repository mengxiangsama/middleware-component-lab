# MySQL：连续 30 天没访问，回来后是否付费

解决报表把月初缺历史、埋点断档或当天较早的付款误当回流付费。[方案和取舍](../../docs/scenarios/dormant-user-return-payment.md)。

## 最小复现

在仓库根目录：

```sh
sh labs/mysql-dormant-return/verify.sh
```

非 root Linux x86_64、Python 3 与 pip、curl、dpkg-deb。沿用固定的 MySQL Community 8.0.46、libaio 和 PyMySQL 1.1.2，回环 TCP/TLS 的一次性库，无需 Docker。应用只需既有 MySQL 驱动。

## 接入和核对

- 上游先把登录会员访问及有效实收时刻统一到同一时区和精度。本实验输入已按北京时间归日，SQL 不再转换；需使用有效收款而非订单创建、通知到达或未支付。以稳定收款引用规范化来源，付款数据中的正额成功收款才参加。窗口从已有历史计算，末尾才筛报表日期。
- 以 `member_id + biz_day` 合并访问，`MIN(visited_at)` 是当日第一笔。以 12 月 2 日为报表日，上一次是 11 月 1 日时，11 月 2 日至 12 月 1 日正好 30 个完整无访日期，`DATEDIFF=31`；上一次是 11 月 2 日则只有 29 个。当天连续访问及多笔实收不重复计人。
- 按来源发布完成日，缺标记同未完成。生产中应在同一个事务/读取版本发布事实与标记，不根据有无事件推断齐备性；只关访问标记只能先判回流，不能定回流付费数。报表只有 `visit_ready=1` 且 `payment_ready=1` 才公布当日最终回流付费数；`member_id=NULL` 为无候选的元信息行，不是会员。
- `NO_PROVEN_PREVIOUS_VISIT` 表示已有历史未证明来过，非“从未访问”。因保留期或历史标记缺失影响识别时，另标覆盖限制；补录应重算受影响的前后访问间隔。当前示例测试关闭标记的变化，未验证真实批次并发或历史保留策略。
- MySQL 的 [LAG 与窗口](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html#function_lag)、[日差](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_datediff)；[查询](returns.sql)、[造表与断言](verify_return.py)。

## 2026-12-10 实测结果

OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2；合成五位会员：

| 数据变化或样本 | 结果 |
| --- | --- |
| 缺 11 月 19 日的访问批次 | 反查中间 30 日发现缺口，回流与付费待统计 |
| 补访问批次，12 月 2 日收款还未关账 | 回流可确认，付费待统计 |
| 两边完成 | 1 位回流后付费；回访前 1 ms 付款和同毫秒不计，首次看到者不计，29 个空白日不计 |
| 同一人两次访问、两次随后成功收款 | 只计 1 人，按布尔存在性而不是联表行数计人 |
| 日期在 LAG 前过滤；无访问的报表 | 前者丢掉所有旧日期；后者区分数据未齐和已齐为零 |

没有接 Quick BI、真实埋点和支付系统；未测规模、退款、时区转换和多个接收源关闭。

## 注册后首次访问并付费

```sh
sh labs/mysql-dormant-return/verify.sh --first-visit
```

同版真实 MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、Linux x86_64 / CPython 3.12.16，2026-12-10。[first-visit.sql](first-visit.sql) 以登记的真实注册日为基线。接入报表时按业务日提交会员首次有效访问、结算成功的支付及各日收齐标记。识别基于稳定会员身份、同一时间口径与注册前本不应有同会员访问；若有更早已观测记录，保守地不归为首次。发出最终人数前，调用方须独立核对报告当日是否齐备，包括没有候选记录时。不同于原模式，覆盖按会员从注册日查到报表日，不用统一最近 30 天假设过去无数据。

| 合成对照 | 结果 |
| --- | --- |
| 11 月 1 日注册，两人 12 月 2 日都访问且随后支付 | A 第一次访问，归迟到首访；B 注册当天已访问，归回流。同一份输入执行两条 SQL，人数各 1，不是同一人。 |
| 11 月 2 日才注册，或当天第一次访问前已支付 | 前者只有 29 个完整日期，后者不算首访后付款。无可信注册日也不计，单列未知。 |
| 10 月 29 日注册，缺 10 月 30 日访问批次 | 最近 30 日齐备仍需待核对；关闭缺失批次后暂归迟到首访；后续补录 10 月 30 日访问后，重新查询移出首访，转到实际回流。 |
| 收款尚未关账、两次访问和两笔付款 | 未关账不公布最终付费；齐备后仍只计一个人。 |

新增模式与原 `verify.sh` 分别运行。未对接实际注册/访问合同、用户重开号、BI、支付、归因顺序或性能，历史更正仅实测同库查询重新分类，不包含产线发布流程。日期函数依据 [MySQL DATEDIFF](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_datediff)和[8.0.46 官方实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_create.cc)。
