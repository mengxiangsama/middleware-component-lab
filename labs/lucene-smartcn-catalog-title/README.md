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

**边界**　这是小目录全量扫描核对。要求至少一个正向样本，不覆盖全空目录发布。新旧规则切换时的并发测试使用同一份源数据。已验证用已知计划重开磁盘目录，现行指针只在单 JVM 内存中。[进程重启自动选版](#restart-selection)见下方独立实验。未验证跨节点同步、线上不停写追平、大目录性能或真实品牌词典。搜索命中不能替代结算时的库存和可售性校验。

[SmartCN](https://lucene.apache.org/core/10_6_0/analysis/smartcn/org/apache/lucene/analysis/cn/smart/SmartChineseAnalyzer.html) · [IndexWriter 提交元数据](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/IndexWriter.html) · [DirectoryReader](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/DirectoryReader.html) · [Lucene 提交测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/index/TestIndexWriterCommit.java)

<a id="postings-check"></a>
## 改名商品的展示和搜索结果不一致，发布前如何发现？

**建议怎么使用？** 对有可信全量快照、能负担逐件检查的单机小目录，在热切换、落盘发布和重启时都验收实际倒排。商品卡片读的是存储字段，搜索读的是词项和位置。即使 `sku=007` 返回的标题是「旅行背包」，写索引时仍可能把「蓝牙耳机」分给它。参见[业务选型与恢复](../../docs/scenarios/product-title-search.md#postings-check)。

### 复现与核对

从仓库根目录运行。需要 JDK 21 含 javac、curl、shasum 或 sha256sum。脚本按[依赖清单](artifacts.txt)校验 core、analysis-common、analysis-smartcn，也可指定 `LAB_LUCENE_JARS` 指向预取目录。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh --postings
```

[VerifyPostings](VerifyPostings.java) 使用真实 FSDirectory，把展示字段与可搜索字段分开写入来构造错误。快照版本 5 含四件在售商品。两个段另有一条已删的 `gone`。每个候选的文档数、按完整 SKU 查出的标题、抽查「苹果手机」命中 `phone` 均正确。先查询候选并断言错误表现，再分别尝试热切换和发布第 2 版。

| 故障 | 可观察到的后果 |
| --- | --- |
| STALE、SWAP | 旧词带出两件而新词为空，或两个词各命中一件却完全对调 |
| REVERSED、GAP | `010` 的 `usb usb cable` 写成倒序或 `usb usb，cable`。词频没变，原短语搜不到 |
| REPEATED、TRUNCATED、EMPTY_STREAM | 多一个 usb、缺 cable、改名商品只有展示标题却没有检索词 |
| EXTRA_SKU、DISPLAY_SKU | 搜 `7` 意外命中 `007`，或标题命中后卡片返回编号 `7` |

**2026-12-22，北京时间**，macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。在线下载、预取各跑一次[完整脚本](verify.sh)，均退出 0。原有分词切换、进程中断、重启和发布竞争回归通过。以下摘录九种拦截中的首尾两条和后续两个 JVM 的结果。

```text
CONTROL stored 007=旅行背包, probe=phone, 蓝牙耳机=[007, 009], 旅行背包=[]
PASS blocked STALE, hot view and CURRENT unchanged
PASS blocked DISPLAY_SKU, hot view and CURRENT unchanged
PASS restart and replay refused stale terms; rebuilt release 2, replay unchanged
PASS fresh JVM: 旅行背包=[007], 蓝牙耳机=[009], 7=0, gone=0
```

### 接入与恢复

1. [TitleCatalog.View.validate](TitleCatalog.java) 通过精确查询将文档号映射到快照 SKU，检查唯一展示字段并拒绝额外可搜索货号。对每件快照标题用该版分词规则重新分析，复制词项字节，从 -1 累加[位置增量](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/analysis/tokenattributes/PositionIncrementAttribute.html)，保留重复词的每个位置。
2. 逐个 [LeafReader](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/LeafReader.html) 过滤已删文档，段内编号加 `docBase` 才能和精确查询结果对应。读取 [PostingsEnum](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/PostingsEnum.html) 的词频和每个位置，匹配一项移除一项，末尾检查有无缺词。对照 [Lucene 官方测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/index/TestDocsAndPositions.java)。
3. [CatalogRelease](CatalogRelease.java) 和内存切换共用校验。失败时原指针不动，若源已变化则暂停接新查询。另在隔离目录预置一份指向错误版本的旧指针，第二个 JVM 拒绝恢复及重放，再从快照重建到新目录，发布下一号，同号同内容重试不改指针。第三个 JVM 重开验证结果。实际处置不要手改指针或原地补文件。

额外内存随目录中的商品数和分词总次数增长。内存热切换在进入同步块前校验，落盘发布在持有文件锁时校验。全量读取会延长发布占锁时间和重启耗时。仍需独立核验源数据与业务短语。未测大目录吞吐、多节点、打分顺序、偏移量或自定义词图。

<a id="restart-selection"></a>

## 商品搜索发布中断，重启后到底该打开哪个目录？

**解决什么业务问题？** 商品 `000123-2` 已删除，`000123-3` 已改为「三星手机 数据线」。磁盘上却同时有删除前的索引、已经发布的标准分词索引和刚建完的 SmartCN 索引。服务在切换时退出，按目录时间挑最新的一份可能提前启用未发布的规则，随便挑能打开的旧目录又可能让已删商品重现。

**建议怎么使用？** 单机能暂停发布和源数据变更、保留多份不可变索引时，让发布者单独记录已批准的目录。启动只读这份 `CURRENT`，再用独立取得的最新完整商品快照和已知查询验收。缺少可信输入就保持未就绪，向调用方报告暂不可用。若每次启动都能接受完整重建的时间，另一个选择是从可信快照按已批准规则重建并验收，省去在多份旧目录间选版。[单进程热切换](#analyzer-cutover)可处理在途查询，本节单独验证停机发布和启动恢复。

### 在发布和启动入口接入

1. **固定输入。** 本节按单个发布者演示，发布和启动验收时冻结源版本。若有多个进程会更新同一指针，另看[同机发布互斥](#local-publishers)。用 [TitleCatalog.build](TitleCatalog.java) 在同一私有根目录生成候选。Lucene 的 `commit()` 让目录有可读提交。由应用另记发布号，源版本 2 可以先用标准分词发布为第 2 版，再用 SmartCN 发布为第 3 版。
2. **记录发布决定。** [CatalogRelease](CatalogRelease.java) 把发布号、源版本、分词规则和候选目录名写成一行，例如 `3 2 SMART_CN candidate-123`。在外部保留经批准的完整请求，重试沿用同一目录。只有全新目录首次部署调用 `initialize`。后续 `publish` 先重开候选，核对元数据、所有 SKU 和标题、短语命中集合。通过后在同目录写临时文件，正常升级须紧接当前发布号且源版本不得倒退，最后用 `ATOMIC_MOVE` 替换 `CURRENT`。
3. **启动搜索。** 在开启流量前调用 `recover`。它按指针载入匹配的读者和分析器，重新验证可信源和查询结果。只要有一项失败就不返回视图。运行中的视图不会自行跟随文件变化，恢复后仍须按既有商品更新流程处理后续变更。这里只在没有并发请求时关闭视图。

以下是与上面两个 Java 文件同包的方法片段。用 `java.util.Map`、`java.util.Set`，允许抛出 `IOException`。`root` 是已有本例第 3 版的 `java.nio.file.Path`。实项目将合成快照替换为可信来源，另备验收用例。

```java
var source = new TitleCatalog.Snapshot(2, Map.of(
        "000123-1", "苹果手机 保护套", "000123-3", "三星手机 数据线"));
var probes = Map.of("苹果手机", Set.of("000123-1"), "三星手机", Set.of("000123-3"));
try (var view = CatalogRelease.recover(root, source, probes)) {
    System.out.println(view.phrase("三星手机") + " deleted=" + view.exact("000123-2"));
}
```

期望 `[000123-3] deleted=0`。同样查询「苹果手机」还应只得到 `000123-1`。

### 结果不明时怎样恢复

| 现场 | 先核对，再处理 |
| --- | --- |
| 候选已提交，临时指针还在 | 启动忽略临时文件。原发布仍符合最新快照时可以服务，否则先重建。核准后用原请求重新发布。 |
| 发布未应答，或移动、清理抛异常 | 重读 `CURRENT` 和实际查询结果。完全相同的请求通过复核后返回 `false`，表示无需再次切换。旧发布号、同号不同目录都拒绝。核对清楚前保留相关文件。 |
| 指针丢失或截断 | 暂停启动与自动发布，不能把空缺当成首次部署。人工核对外部发布记录、源版本和目录，恢复可信记录后再验收。本例只验证拦截。 |
| 指针可读，但目标目录不存在或查询不符 | 隔离损坏目录。用最新可信数据和已批准规则另建新目录，按下一个发布号发布并重启复核。旧请求、旧读者和待核对记录不再引用后，才回收旧目录。 |

### 实测命令和证据

在仓库根运行。使用上节相同的 JDK 21、curl、摘要工具和[三个固定版本的 JAR](artifacts.txt)。需要可写的本地临时目录和支持原子替换已有文件的文件系统。不支持时停止发布，不要先删除旧指针。可用 `LAB_LUCENE_JARS` 指定预取目录。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh --restart
```

2026-12-17，北京时间，macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。一次在线下载、两次预取均核对 SHA-256 并通过。[脚本](verify.sh)先跑原内存和切换测试，再让[九个独立 JVM](VerifyRestart.java)依次操作同一临时磁盘目录。两个发布进程分别在暂存完成后、发布返回但外部尚未收到回执时调用 `halt`，脚本核对退出码 71、72，其余阶段必须为 0。末五行断言结果如下。

```text
PASS revision 1 blocked after deletion; release 2 rebuilt from revision 2
PASS before move: committed SmartCN ignored, restart uses release 2 STANDARD
PASS after move: release 3 SMART_CN, replay unchanged, old and conflicting requests blocked
PASS missing/truncated pointer, missing directory and wrong tokens blocked; rebuilt release 4
PASS restart release 4: Apple=[000123-1], Samsung=[000123-3], deleted 000123-2 absent
```

第 1 版中三件商品都命中「苹果手机」。第 2 版起核对改名、删除和 SKU 前导零。故障对照还把同数、同标题、元数据标为 SmartCN 的目录换成实际按单字分词的索引，启动时短语核对失败。第 4 版重建后再开新进程通过。

**本节边界**　这组重启用例只验证单机、串行、合成小目录和进程中断。原子替换已有文件依赖文件系统实现。没有验证掉电持久性、多发布者竞争、跨节点追平、外部审批或全量回档。若指针与源一起回退，或同一源版本下被换回另一份完整有效的旧发布记录，单靠本地校验不能判定哪次审批最新。

[Lucene 提交元数据](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/IndexCommit.html) · [JDK 21 文件移动](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html) · [JDK 21 Runtime.halt](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Runtime.html)

<a id="local-publishers"></a>
## 定时重建与人工重试同时发布，怎样保住已切换的商品目录？

**解决什么业务问题？** 发布号只能对应一个确定的目录。两个任务各自写完索引，即使只用原子移动，也可能先后把不同的第 2 版写进 `CURRENT`。后到任务重复了同一发布号，搜索结果和先前收到的发布回执却对不上。

**建议怎么使用？** 在[单机商品搜索](../../docs/scenarios/product-title-search.md#local-publishers)中允许并行构建不同目录，所有写入发布指针的进程统一使用 [CatalogRelease](CatalogRelease.java)。需要支持操作系统文件锁和同目录原子替换的私有本地文件系统。接入前先停用绕开此入口的旧脚本。

### 接入顺序

1. 为每次构建生成独立候选。Lucene 的索引写锁保护各自的候选目录，多个候选不会借此互斥。审批通过后保留原请求和不可变目录。只有真正首次部署才调用 `initialize`，不要用它补写丢失的 `CURRENT`。
2. 在目录根使用 `FSDirectory` 和 `NativeFSLockFactory` 取得同一把 `publish.lock`。持锁期间检查初始化条件或当前发布，随后调用 `Source.latest()`，核对目录和业务探测结果。重试也需重新验证。临时指针写完再检查锁有效性，最后用 `ATOMIC_MOVE` 替换。全量核对期间其他发布者无法进入，建议给数据读取设超时。
3. 文件锁只能约束协作的发布进程。商品源需要独立保证快照可信，读取到完成替换期间不能换版。若源已经冻结，可直接传入该快照。候选过旧时停止切换，重建后重新审批。启动时按[重启流程](#restart-selection)验证指针和查询结果。运行中的读者需另行刷新。
4. 保留锁文件，不按文件是否存在判断持锁。所有仍被读者、已批准请求或待确认发布引用的目录都要保留。不要在持锁期间回收另一个进程正在准备的目录。

下面的 Java 片段和 [TitleCatalog](TitleCatalog.java) 在同一包，使用 `java.nio.file.*`、`java.util.*`，方法允许抛出 `IOException`。`root` 是已有[第 1 版商品](VerifyRestart.java)的独立实验根目录。用未使用过的 `request-2` 文件演示保存批准请求。**重试从读取原请求开始**，无需重新构建。实项目应由可信发布记录提供批准内容。

```java
var source = new TitleCatalog.Snapshot(2, Map.of(
        "000123-1", "苹果手机 保护套", "000123-3", "三星手机 数据线"));
var probes = Map.of("苹果手机", Set.of("000123-1"), "三星手机", Set.of("000123-3"));
var plan = new TitleCatalog.Plan(2, source, TitleCatalog.Rules.SMART_CN);
var dir = TitleCatalog.build(root, plan);
var request = new CatalogRelease(2, source.revision(), plan.rules(), dir.getFileName().toString());
Files.writeString(root.resolve("request-2"), request.encode(), StandardOpenOption.CREATE_NEW);

// 演示期间数据已冻结。实际接入时在回调内读取权威版本及完整商品目录。
CatalogRelease.Source authority = () -> source;
System.out.println("switched=" + request.publish(root, authority, probes));
var retry = CatalogRelease.read(root.resolve("request-2"));
System.out.println("replay=" + retry.publish(root, authority, probes));
try (var view = CatalogRelease.recover(root, authority.latest(), probes)) {
    System.out.println(view.phrase("三星手机") + " deleted=" + view.exact("000123-2"));
}
```

期望依次输出 `switched=true`、`replay=false`、`[000123-3] deleted=0`。两次发布成功返回时，第一次切换目录，第二次确认原请求仍在生效。

| 观察到的结果 | 发布任务怎样处理 |
| --- | --- |
| `LockObtainFailedException` | 检查是否有其他发布者，有限退避后按原请求重试。持续失败时核对锁实现、路径和权限，不能删除锁文件强行接管。 |
| 发布号相同，规则或目录不同 | 拒绝覆盖。即使标题相同，重新构建出来的目录也有不同身份。核清哪份获批后再安排下一版。 |
| 指针可能已移动，未收到回执 | 重读完整指针，对照最新商品快照和搜索结果。完全相同且验收通过时重试返回 `false`。若已推进到更高发布号，当前指针无法证明旧请求当时是否成功，需查外部历史。 |
| 其他 I/O 异常、指针缺失或源数据不符 | 暂停自动发布，按[故障核对](#restart-selection)处理。旧视图不再符合商品快照时不得用于新请求。 |

### 实测与复现

沿用本页的 JDK 21、curl、摘要工具和[三份 JAR 的固定摘要](artifacts.txt)。从仓库根运行。脚本创建独立临时目录，先复跑分词、切换和重启，再运行竞争测试。已预取三份依赖时可指定 `LAB_LUCENE_JARS`。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh --publishers
```

2026-12-17，北京时间，macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。在线下载一次、本地预取两次，核验 SHA-256 和业务断言均通过。另在独立测试目录编译运行上方接入片段。

[竞争测试](VerifyPublishers.java)用父子 JVM 访问同一临时根目录，子进程在指定位置发就绪信号，父进程确认后再竞争。无锁对照在两边都读过第 1 版时放行，两个候选目录都能被选中。正式路径在持锁读取快照时暂停子进程，分别验证完成发布和强制终止。后者在移动前终止，锁文件留在原位，另一进程用原请求接续。最后由新 JVM 重读第 3 版。

```text
PASS unlocked control: release 2 SMART_CN overwritten by release 2 STANDARD
PASS revision 2 blocked a stale release 2 built before deletion
PASS busy: rival, exact retry and initialize blocked; release 2 SMART_CN won
PASS exact replay unchanged; same number with other rules or directory refused
PASS holder killed: lock file retained, release 2 intact; original request installed 3 once
PASS fresh JVM: release 3 STANDARD, Apple=[000123-1], Samsung=[000123-3], deleted=0
```

合成小目录。未验证源持续变更、外部审批、已打开读者的跨进程刷新、网络文件系统、跨节点互斥、掉电或整机回档。[Lucene 本地文件锁](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/store/NativeFSLockFactory.html) · [获取目录锁](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/store/Directory.html) · [上游锁测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/store/TestNativeFSLockFactory.java) · [JDK 文件移动](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html) · [子进程终止与等待](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Process.html)
