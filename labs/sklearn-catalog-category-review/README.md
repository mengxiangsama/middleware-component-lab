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
