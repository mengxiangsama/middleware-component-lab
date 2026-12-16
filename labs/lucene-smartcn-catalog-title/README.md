# Lucene SmartCN：中文商品关键词与精确 SKU 分开查询

## 解决什么问题，怎么使用

用户搜「苹果手机」，希望找到苹果手机保护套，而不是只要标题含「苹果」或「手机」就算命中。后台又允许按完整 SKU `000123-1` 定位商品，不能丢前导零或后缀。标题和标识应使用不同字段策略。

需要 JDK 21、curl、sha256sum 或 shasum 与能访问 Maven Central 的网络。样例使用 Lucene 10.6.0 的 core、analysis-common、analysis-smartcn 依赖，自动删除临时依赖。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh
```

## 接入步骤

1. 标题用 `TextField` 和 `SmartChineseAnalyzer` 写入词项位置。SKU 用 `StringField` 存原样，不交给分词器。
2. 对明确要查连续词的标题搜索，用同一分析规则经 `QueryBuilder.createPhraseQuery("title", text)` 构造查询。生产可以按需要另配普通关键词搜索，但要以真实商品标题核对召回差异。
3. SKU 用 `TermQuery` 直接匹配完整标识。标题匹配只是候选展示，不用这个字段替代商品状态和库存判断。
4. 若改变已上线索引的分词器，先[按完整目录重建并切换搜索视图](#analyzer-cutover)，不能只换查询端分词。字典对品牌和新词的覆盖也要实测。

## 如何核对

2026-12-04 在 Debian 13 x86_64、OpenJDK 21.0.13.1 和 Lucene 10.6.0 [首次验证](../../docs/maintenance-log.md)。2026-12-17 在下方 Mac 环境复跑[内存示例](Verify.java)。SmartCN 把「苹果手机」分成「苹果」「手机」，标准分词对这组汉字产生单字。用 SmartCN 查询真实内存索引只命中 `000123-1`；把查询误换成标准分词，返回空。SKU `000123-1` 精确命中，`123-1` 不命中。未测试搜索服务集群、分析插件兼容或生产召回率。

[Apache Lucene SmartCN 官方测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/smartcn/src/test/org/apache/lucene/analysis/cn/smart/TestSmartChineseAnalyzer.java) · [Lucene QueryBuilder 官方源码](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/util/QueryBuilder.java)

<a id="analyzer-cutover"></a>

## 换中文分词后只能搜到新商品，怎样安全切换和回退？

**解决什么业务问题？** 标题都是「苹果手机 保护套」，老 SKU 用标准分词，新 SKU 改用 SmartCN。对同一目录执行短语查询，按单字查只得到老 SKU，按词查只得到新 SKU。即使商品总数正确，两边都漏搜。切回昨天的目录还可能让已删除的商品重新出现。

**建议怎么使用？** Java 单机服务能取得可信的、按版本递增的完整商品目录，且能留出第二份索引的空间时，在独立目录用新规则重建，验收后把读者和查询分析器一起切换。回退规则也要沿用最新商品数据。只需要按完整 SKU 定位时保留精确字段即可。如果要找任意连续字符，先比较[主表子串查询](../../docs/scenarios/product-title-search.md)的语义和代价。

### 在商品服务里接入

1. **同步入口**　[TitleCatalog.Snapshot](TitleCatalog.java) 接收权威批次号和 `SKU → 完整标题`。输入应是已确认完整且 SKU 唯一的可搜索集合，在转成 Map 前处理重复、缺页和来源争议。缺项视为从搜索目录删除。索引目录各自的提交序号不能拿来比较业务新旧。
2. **构建任务**　从 `plan` 取得当前发布代次、源快照和目标规则。`build` 在独立路径写入 `FSDirectory`，提交时记录源版本、字段格式、规则和 Lucene 版本。标题用带位置的 `TextField`，同时保留原文供核对。SKU 用 `StringField`，保留前导零与后缀。
3. **切换入口**　`install` 重开已提交目录，先核对元数据、总数、每个 SKU 恰好一条、存储标题和已知短语的完整命中集合。再在锁内重核源快照和发布代次，一次更换整个搜索视图。应预先从业务样本确定正确答案，至少给一组有命中的查询。样本只能检出覆盖到的差异。
4. **查询入口**　一次 `read` 内使用同一对读者和分析器。`phrase` 按连续词查标题，分析后无词返回空集合。`exact` 用完整 SKU 做 `TermQuery`，此例返回命中文档数。不要把读者、分析器或延迟求值的结果带出回调。同一份商品数据换规则时，已开始的查询可以用旧视图完成，最后一个使用者退出后才关闭它。

下面的代码放入与 [TitleCatalog.java](TitleCatalog.java) 同包、允许抛出 IOException 的方法内，导入 `java.util.Map` 和 `java.util.Set`。`root` 为独立的可写临时目录（`java.nio.file.Path`）。这个最小例子从第 2 版直接建 SmartCN，完整切换见[验收程序](VerifyCutover.java)。

```java
var source = new TitleCatalog.Snapshot(2, Map.of(
        "000123-1", "苹果手机 保护套", "000123-3", "三星手机 保护套"));
try (var catalog = new TitleCatalog(source)) {
    var plan = catalog.plan(TitleCatalog.Rules.SMART_CN);
    var path = TitleCatalog.build(root, plan);
    catalog.install(plan, path, Map.of("苹果手机", Set.of("000123-1")));
    var matches = catalog.read(v -> v.phrase("苹果手机"));
    int exact = catalog.read(v -> v.exact("000123-1"));
    System.out.println(matches + " exact=" + exact);
}
```

预期输出 `[000123-1] exact=1`。目录归调用方管理，所有相关读者关闭后再回收已确认不用的目录。

### 失败与恢复

- **重建时收到了新目录**　调用 `advance` 发布新的源快照。相同版本相同内容可重放，旧版或同版不同内容被拒绝。源版本推进后，旧版不能再服务新请求，接口以 `catalog not ready` 提示暂不可用。不能把它当成“没有符合条件的商品”。按最新快照重新建库后再开放。已取得旧视图的在途请求不被撤回。
- **验收失败或重复切换**　未提交、校验不通过、源数据变化或另一次发布已先完成时，不安装该候选。当前视图只有在源版本仍有效时才能继续查询。原计划不能重复生效。切换后关闭旧读者也可能报错，先用 `serving(plan)` 确认现行计划，不能仅凭异常就切回旧目录。
- **回退分词规则**　重新取得当前计划，使用同一份最新源数据上已验收的旧规则目录，或重建它。旧版数据的目录即使能打开也不能用。保留当前目录直到替代版本通过验收。

### 从仓库根验证

需要 JDK 21（含 javac）、curl、sha256sum 或 shasum，以及 [Lucene 10.6.0 的三个依赖](artifacts.txt)。[脚本](verify.sh)下载并核验 JAR，先运行原内存示例，再执行真实磁盘实验。也可设置 `LAB_LUCENE_JARS` 指向只读预取目录，文件按清单第二列加 `.jar` 命名。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh --cutover
```

2026-12-17，macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。一次从头下载与两次预取运行的业务断言一致。JDK 关于向量模块和原生访问的提示不参与结果判断。退出码为 0，并出现以下五行。

```text
PASS mixed directory: standard=[000123-1] SmartCN=[000123-14]
PASS source 1 -> 2: stale candidate blocked, stale reads paused, standard rebuilt
PASS missing commit, wrong rules, duplicate SKU, missing probe and mislabeled index rejected; live unchanged
PASS 12 Apple hits, Samsung=[000123-3], exact SKU keeps zeros; old request finished, reader released
PASS disk reopen and rollback: old directory would restore 000123-2; source 2 keeps it absent
```

第一组是两个同名商品的混写反例。第二组从 13 件商品开始，删除 `000123-2`，将 `000123-3` 改为「三星手机 保护套」，新增 `000123-14` 和一条只含「苹果」的标题。最新 14 件商品中「苹果手机」命中 12 件，「三星手机」仅命中改名后的 SKU，按 `123-1` 查不到 `000123-1`。另外核对了目录无提交、等量重复 SKU、分词规则标注错误、旧请求跨切换完成、重开目录和回退。

**边界**　这是小目录全量扫描核对。要求至少一个正向样本，不覆盖全空目录发布。新旧规则切换时的并发测试使用同一份源数据。已验证用已知计划重开磁盘目录，现行指针只在单 JVM 内存中。未验证进程重启自动选版、跨节点同步、线上不停写追平、大目录性能或真实品牌词典。搜索命中不能替代结算时的库存和可售性校验。

[SmartCN](https://lucene.apache.org/core/10_6_0/analysis/smartcn/org/apache/lucene/analysis/cn/smart/SmartChineseAnalyzer.html) · [IndexWriter 提交元数据](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/IndexWriter.html) · [DirectoryReader](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/DirectoryReader.html) · [Lucene 提交测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/index/TestIndexWriterCommit.java)
