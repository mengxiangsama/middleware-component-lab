# scikit-learn 给中文商品标题做类目预览和人工复核分流

## 这个组件在项目中解决什么问题

商品入库时，运营想先看到可能的类目和参考标题，又不希望系统把陌生商品或跨类目的同名商品自动归错类。字符 TF-IDF 不依赖外部分词或模型服务，可以给出一个本机、可复现的近似匹配基线。

预期是返回候选类目、命中的已有标题和余弦相似度。第一名分数太低、或者领先第二类太少，就交给人工复核。实验不自动发布商品。

## 怎么使用

1. 准备 Python 3.11+，在虚拟环境运行 `python -m pip install -r labs/sklearn-catalog-category-review/requirements.txt`。从已经核对过的数据准备「持久类目代码、参考标题」对；不要用待审核批次本身当参考集。
2. [排序代码](rank_catalog.py) 规范化标题后，使用 `TfidfVectorizer(analyzer="char", ngram_range=(2,3))` 建立字符特征。向量使用 L2 归一化，因而与参考集的 `linear_kernel` 求得余弦相似度。每个类目仅保留最高匹配，再比较两个不同类目。
3. 预览页显示候选、参考标题和复核原因。样例阈值为 0.24、领先差为 0.08，只为演示；正式阈值要用单独的已标注样本按误分与复核量校准，评分不是置信概率。后台应再次校验类目有效性，不能绕过人工确认。

```sh
python3 -B -m unittest discover -s labs/sklearn-catalog-category-review -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、scikit-learn 1.8.0。真实运行 TF-IDF 和余弦计算，但数据是合成的，不调用模型 API 或商城。

| 商品标题 | 实测 |
| --- | --- |
| 球星签名收藏卡 | 预览球星卡类，显示命中的参考标题 |
| 服务器连接超时 | 相似度为 0，送人工复核 |
| 收藏补充包 | 两个不同类目都匹配到 1，虽得分最高仍送人工复核 |

仅为小词表基线。文本相似不代表同义理解，也没有测过生产分类准确率。

- [scikit-learn TF-IDF API](https://scikit-learn.org/1.8/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html) · [官方文本示例](https://scikit-learn.org/1.8/auto_examples/text/plot_document_classification_20newsgroups.html) · [1.8.0 官方实现](https://github.com/scikit-learn/scikit-learn/blob/1.8.0/sklearn/feature_extraction/text.py)

<a id="category-policy-holdout"></a>

## 调好类目推荐阈值后，用独立商品检验是否适合上线

**解决什么问题？** 随机拆标题容易把同款的两个规格分到参考集和测试集，看起来准，但难以预测新商品，尤其是套装的配件和包装。运营要同时知道错推多少、多少件仍要人工处理。

**建议怎么使用？** 先从后台取可信商品族 ID 或经核对的同款组及人工类目，按组拆为参考、校准和留出三份；参考集训练，校准集选择阈值和领先差，只用冻结参数跑一次独立留出。归一化后完全相同的标题跨组也先检查，本例直接拒绝；线上广泛同名时应核查这些样本，不能悄悄删掉困难案例。标记无合适类目或必须复核的样本，单列错推、正确建议、人工复核，保留分母和产品族。相似度不是置信概率。

1. 在离线发布门禁运行，[实现](verify_eval.py)只在校准集取零错推且建议量较大的候选策略。真正上线需要按业务代价和样本量确定误推及复核预算，不适用本例阈值或零错误门槛。
2. 留出不达标就保留人工流程，不在同一留出上反复调到通过。补配件、同名等案例，复核商品族和类目，并用新独立留出重验。
3. 若只需要建议，不必保存结果；若需要运营确认入库，仍须使用[MySQL 版本确认](../../docs/scenarios/catalog-category-approval.md)，评估通过也不是自动保存授权。

准备本目录固定依赖（scikit-learn 1.8.0）后，从仓库根运行：

```sh
python3 -B labs/sklearn-catalog-category-review/verify_eval.py
python3 -B -m unittest discover -s labs/sklearn-catalog-category-review -v
```

**2026-12-17 实测**：OpenAI 托管 Linux x86_64、Python 3.12、scikit-learn 1.8.0，真实 TF-IDF。当时核对了同族和首尾空白变化的同名样本。英文大小写见[后续修复](#title-leakage)。校准 5 条，默认 3 正确/1 错推/1 复核；选定样例阈值 0.85、领先差 0.08 后 2/0/3。独立留出 4 条仍有 1 条配件被高分错推（1 正确/1 错推/2 复核），故不放行。合成极小样本只证明流程与失败门禁，不能据此承诺生产准召、行业阈值、吞吐、API 或实际上线。

[scikit-learn 分组评估](https://scikit-learn.org/1.8/modules/cross_validation.html#cross-validation-iterators-for-grouped-data) · [上游分组切分源码](https://github.com/scikit-learn/scikit-learn/blob/1.8.0/sklearn/model_selection/_split.py)。

<a id="title-leakage"></a>

## 商品族不同，为什么类目评估仍会把旧标题当新品？

**解决什么业务问题？** 商家换了 SKU 和商品族编号，参考样本叫 `ＮＢＡ　收藏卡盒`，留出样本叫 `nba 收藏卡盒`。两者在本模型里得到完全相同的字符特征。若把后者算进新品评估，运营可能因为一条重复样本的满分而采用不可靠的建议。

**建议怎么使用？** 在离线选阈值之前调用 [`assess(reference, calibration, holdout, policies)`](verify_eval.py)。只需要人工预览时可直接用[排序器](rank_catalog.py)，不要拿预览分数证明泛化效果。需要确认保存时另走 [MySQL 版本检查](../mysql-catalog-category-approval/README.md)。

1. 为每条样本提供 `Row(可信商品族 ID, 原标题, 人工类目)`。参考集必须有类目，另两组可以用 `None` 表示只能人工处理。三组都要有样本。函数固定输入后，先比去掉首尾空白的商品族 ID，再比标题。参考、校准、留出任意两组有冲突都报错，异常只标出相关组名。空白标题或族号也阻断训练。
2. 核查和 TF-IDF 共用 `normalized`，依次做 Unicode NFKC、合并空白、用 `str.lower()` 转小写。保留原始命中标题给运营核对。不要换成更强的 `casefold()`，也不要吞掉型号前导零。参考集内同名跨类仍保留，分差不足时转人工。
3. 冲突时冻结本次发布，核实同款关系，把同一族及同名关联的样本分到同一侧，再用未参与调参的独立样本重验。若运营要看回购老款的表现，单独报告老款，不要混进新品指标。不得按分数删掉难例。校准集找不到零错推策略时停止，留出错推则维持人工流程。

**复跑。** 仓库根目录，激活独立 Python 3.11+ 虚拟环境。以下示例只使用合成样本，不需要数据库。

```sh
python -m pip install -r labs/sklearn-catalog-category-review/requirements.txt
python3 -B -m unittest discover -s labs/sklearn-catalog-category-review -v
python3 -B labs/sklearn-catalog-category-review/verify_eval.py
PYTHONPATH=labs/sklearn-catalog-category-review python3 -B - <<'PY'
from test_eval import REF, CAL, LEAK, POLICIES
from verify_eval import assess

try:
    assess(REF, CAL, LEAK, POLICIES)
except ValueError as error:
    assert str(error) == "normalized exact title crosses splits (reference, holdout)"
    print("REJECT", error)
else:
    raise AssertionError("duplicate reached evaluation")
PY
```

**2026-12-18 实测。** macOS 26.5 arm64、CPython 3.13.7、scikit-learn 1.8.0、NumPy 2.5.5、SciPy 1.18.1。使用[对照数据与回归断言](test_eval.py)中的商品标题和候选阈值。括号中的三个数依次表示正确、错推、人工复核。

| 输入 | 观察结果 | 怎么判断 |
| --- | --- | --- |
| [修复前的检查](https://github.com/mengxiangsama/middleware-component-lab/blob/9ba74bc2e0c2159c21a4e73ab206919415bf16fc/labs/sklearn-catalog-category-review/verify_eval.py)加上上述合成对照 | 检查接受，阈值 0.95、领先差 0.08，校准和留出均为 `(1, 0, 0)` | 这一条重复标题会满足演示放行条件，不能证明对新品有效 |
| 修复后同一对照 | `REJECT normalized exact title crosses splits (reference, holdout)` | 在拟合前退出，不计为正确或错推。三组两两交叉、每对三种同名写法均已核对 |
| 原有五条校准、四条留出 | 校准 `(2, 0, 3)`，留出 `(1, 1, 2)`，输出 `no rollout` | 10 项测试通过表示逻辑符合预期。原有样本仍有配件错推，维持人工复核 |
| 留出换成另一族的 `ＮＢＡ 收藏卡盒礼装` | 标题检查通过，相似度仍约为 1 | 新增片段不在参考词表中。标题检查无法辨认所有近似同款，也不能替代商品族核查 |

未验证真实目录准确率、自动识别近似同款或自动发布。参见 [scikit-learn 数据泄漏说明](https://scikit-learn.org/1.8/common_pitfalls.html#data-leakage)、[1.8.0 文本预处理实现](https://github.com/scikit-learn/scikit-learn/blob/1.8.0/sklearn/feature_extraction/text.py)和 [Python Unicode 归一化](https://docs.python.org/3.13/library/unicodedata.html#unicodedata.normalize)。
