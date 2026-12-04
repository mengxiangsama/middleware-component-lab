# Lucene SmartCN：中文商品关键词与精确 SKU 分开查询

## 解决什么问题，怎么使用

用户搜「苹果手机」，希望找到苹果手机保护套，而不是只要标题含「苹果」或「手机」就算命中。后台又允许按完整 SKU `000123-1` 定位商品，不能丢前导零或后缀。标题和标识应使用不同字段策略。

需要 JDK 21、curl 与能访问 Maven Central 的网络。样例使用 Lucene 10.6.0 的 core、analysis-common、analysis-smartcn 依赖，自动删除临时依赖。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh
```

## 接入步骤

1. 标题用 `TextField` 和 `SmartChineseAnalyzer` 写入词项位置。SKU 用 `StringField` 存原样，不交给分词器。
2. 对明确要查连续词的标题搜索，用同一分析规则经 `QueryBuilder.createPhraseQuery("title", text)` 构造查询。生产可以按需要另配普通关键词搜索，但要以真实商品标题核对召回差异。
3. SKU 用 `TermQuery` 直接匹配完整标识。标题匹配只是候选展示，不用这个字段替代商品状态和库存判断。
4. 若改变已上线索引的分词器，需要重建受影响的索引或字段，并验证切换，不能只换查询端分词。字典对品牌和新词的覆盖也要实测。

## 如何核对

SmartCN 把「苹果手机」分成「苹果」「手机」，标准分词对这组汉字产生单字。用 SmartCN 查询真实内存索引只命中 `000123-1`；把查询误换成标准分词，返回空。SKU `000123-1` 精确命中，`123-1` 不命中。未测试搜索服务集群、分析插件兼容或生产召回率。

[Apache Lucene SmartCN 官方测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/smartcn/src/test/org/apache/lucene/analysis/cn/smart/TestSmartChineseAnalyzer.java) · [Lucene QueryBuilder 官方源码](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/util/QueryBuilder.java)
