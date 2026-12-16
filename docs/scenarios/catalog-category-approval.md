# 商品类目预览与人工确认

**解决什么业务问题？** 运营需要先看商品标题对应的类目和参考标题，再决定是否保存；等待期间，改标题、调目录或停用类目都可能使预览失效。

**建议怎么使用？** 用现成规则或 TF-IDF 做候选，阈值不足时转人工。要保存归类时，应用记录推理读到的商品版本和候选类目语义版本，确认接口在 MySQL 同一事务验当前状态并写归类与回执。模型不能替代业务裁决。

| 方案 | 适用条件与取舍 |
| --- | --- |
| [本地 TF-IDF](../../labs/sklearn-catalog-category-review/README.md) | 可信历史标题可用、先做低成本预览；相似度不能当置信概率，既不提交归类，也不能保证陌生商品语义。 |
| [MySQL 版本化确认](../../labs/mysql-catalog-category-approval/README.md) | 后端保存预览后可确认归类；换成规则、人工建议或结构化模型输出也应保留版本门禁；需要统一各写入口的版本策略。 |

客户端取候选和参考标题。确认只提交预览号；后端先做身份及商品授权，再锁预览、商品、类目，只提交匹配的版本。过期要重新预览；无候选就人工判断；原号重试还原的是历史回执，不表示该类目当前仍然能用。只查类目是否启用、或不加锁先查再写，都无法覆盖旧预览。若还要重现模型当时对全部候选的排名，另保存整个候选集或模型版本；本例只验证候选类目仍适用。

[目录夹具](../../labs/mysql-catalog-category-approval/schema.sql) · [确认代码](../../labs/mysql-catalog-category-approval/approval.py) · [执行命令和验证范围](../../labs/mysql-catalog-category-approval/README.md) · [并发业务断言](../../labs/mysql-catalog-category-approval/verify_approval.py)。

2026-12-16，真实 scikit-learn 1.8.0 排序结果经 PyMySQL 1.1.2 进入隔离 MySQL 8.0.46/InnoDB：仍有效但改路径的候选被拦住，竞争中核对了实际行锁等待；新预览审批后只写一次，提交前失败不留半笔。无生产目录、审批权限、线上流量或模型 API 联调。商品改名后搜索仍命中旧标题属于[搜索投影](product-title-search.md)，不是确认旧建议。
