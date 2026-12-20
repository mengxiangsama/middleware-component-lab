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

<a id="category-policy-holdout"></a>

## 商品类目建议阈值调好了，怎么判断能不能给运营用？

按可信商品族分开参考、校准和独立留出样本，不按单条 SKU 随机拆。校准选定阈值之后，独立报告「建议正确、建议错类、人工复核」；没过门槛就不放行，并准备新的留出再测。

[流程、命令与实测](../../labs/sklearn-catalog-category-review/README.md#category-policy-holdout) · [分组校验、真实打分和门禁](../../labs/sklearn-catalog-category-review/verify_eval.py)。scikit-learn 1.8.0 合成案例中，校准零错推仍有留出配件错类。未验证生产准确率，也不替代确认接口的版本检查。

<a id="title-leakage"></a>

## 换了 SKU，标题只改大小写，类目测试全对能上线吗？

先暂停放行。若目的是衡量新品，按可信商品族拆组，并在训练前用[排序器的标题处理](../../labs/sklearn-catalog-category-review/rank_catalog.py)检查三组间的同名样本。只分 SKU 或商品族会漏掉换号重刊。只看分数也分不清新品与同名老款。确实要测老款时单列结果。核实同款后重新分组并换独立留出，保留参考集内部跨类同名触发的人工复核。

- [离线评估入口](../../labs/sklearn-catalog-category-review/verify_eval.py)先固定三组输入，再检查族号及 NFKC、空白、小写归一后的标题。任意两组重合就拒绝本批，不给分。运行 `python3 -B -m unittest discover -s labs/sklearn-catalog-category-review -v` 和 `python3 -B labs/sklearn-catalog-category-review/verify_eval.py`。参见[最小依赖、对照命令和输出](../../labs/sklearn-catalog-category-review/README.md#title-leakage)及[回归样本](../../labs/sklearn-catalog-category-review/test_eval.py)。
- 2026-12-18，macOS arm64、scikit-learn 1.8.0，合成对照中全角大写与半角小写同名从满分误放变为拟合前拒绝。原留出仍为 1 正确、1 错推、2 人工，保持人工复核。近似标题加“礼装”仍可满分，不能据此证明自动识别同款或生产准确率。
- 同日单独运行 `sh labs/mysql-catalog-category-approval/verify.sh`，用同一排序器联调 MySQL 8.0.46 和 PyMySQL 1.1.2，[确认旧预览阻断、回滚与回执重放](../../labs/mysql-catalog-category-approval/README.md#mac-approval)。离线检查不需要数据库，评估结果也不授权写库。

<a id="ancestor-release"></a>
## 上层移到另一个同名目录，怎样拦住旧预览又保留无关分支？

**解决什么业务问题？** 球星卡直属父级没变，两个「收藏」显示同名，但目录归属已变。只比直接父级或路径文字会让旧商品建议通过。

**建议怎么使用？** 固定小目录有完整输入和稳定编号时，先用 SQLite 检查目录，再由 MySQL 一次提交整版及祖先 ID 链有变的叶子规则版本。scikit-learn 预览沿用读取时的规则版本，确认等锁后校验。这样要锁小目录的所有规则行，但无关分支仍能按旧预览确认。若任何调整都要全部重选，核对目录总版本更简单。只查空号、孤儿和环看[独立审计](../../labs/sqlite-category-path-audit/README.md)。

- [暂存约束](../../labs/sqlite-category-path-audit/staging.sql)和[路径检查](../../labs/sqlite-category-path-audit/audit.sql)拒绝空号自动补根及无效路径。[目录头](../../labs/mysql-catalog-category-approval/tree.sql)和[发布事务](../../labs/mysql-catalog-category-approval/tree_release.py)按权威源版本串行，当前版同内容重放不递增，同版冲突与迟到旧版拒绝。改回原路径也要推进版本。过期后重新预览，已确认的历史回执保留。
- Python 3.11 以上、本机 Docker 与已有 MySQL 8.4 镜像，按[依赖和接入步骤](../../labs/mysql-catalog-category-approval/README.md#ancestor-release)准备后，从仓库根运行 `python3 -B labs/mysql-catalog-category-approval/verify_tree.py`。见[并发与回滚断言](../../labs/mysql-catalog-category-approval/verify_tree.py)。
- 2026-12-20，macOS arm64、SQLite 3.50.4、scikit-learn 1.8.0、MySQL 8.4.13 联调。球星卡规则 8→9→10，确认实际等待主键锁后旧预览失效，玩具预览可用。另一分支变更同时推进两个叶子版本。未验真实权限、大目录、动态增删、规则继承或历史迁移。

<a id="immutable-preview-fields"></a>

## 类目草稿未发布，为什么同版本预览的必填字段变了？

`Map.copyOf` 不会复制映射中的可变列表。Java 接到完整候选后，把每个字段列表复制为不可变数据，再冻结外层并整版切换。一笔预览只读一次快照；审批仍按数据库中的当前版本裁决。若列表内不是字符串等不可变元素，应先转换元素。

[运行与接入](../../labs/jdk-category-preview-snapshot/README.md) · [真实 JDK 验证](../../labs/jdk-category-preview-snapshot/Verify.java)。合成评级卡的版本 1 一直缺「评级」，草稿未发布时不会改成缺「语言」；新版本发布后才改变。只验证本地快照，没有联调数据库或审批接口。
