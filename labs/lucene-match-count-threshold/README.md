# 商品搜索显示「至少 1001 件」，改价后怎么继续翻页？

**解决什么业务问题？** 用户按价格从低到高找商品。刚看过的 A 涨价后又出现在第二页，没看过的 C 降价后却消失了。即使前后都命中四件，总数也查不出这次重复和遗漏。

**建议怎么使用？** Java 服务已经用 Lucene，且用户希望看完首次搜索的结果时，短时保留当次搜索的读者。按价格和唯一 SKU 排序，每次多取一件判断能否继续。需要看到最新价格时重新搜索，结算前另查权威价格、库存和可售状态。同机进程退出后还需续读时，见[保留已提交的索引副本](#lucene-restart-pages)。

## 先区分总数与下一页

| 页面要回答的问题 | 应该读什么 | 代价或限制 |
| --- | --- | --- |
| 搜到多少件？ | 看 `totalHits.relation()`。仅 `EQUAL_TO` 显示确数，`GREATER_THAN_OR_EQUAL_TO` 显示「至少 X 件」 | 下限不代表最后一页，具体值随查询和索引变化 |
| 业务必须给精确数吗？ | 用同一 `IndexSearcher` 和同一查询（含过滤条件）调用 `count(query)` | 需要额外统计。精确数也不能让两次查询自动共享快照 |
| 还能继续看吗？ | 按同一排序取 `pageSize + 1` 件，只有多出一件才给续页游标 | 适合向后翻页。最后一页恰好装满也能停，不提供任意跳页 |

[Verify.java](Verify.java) 用 2400 件合成商品验证第一、二行。2026-12-08 在 Debian 13、JDK 21.0.13.1、Lucene 10.6.0 实测，搜 scanner 取 5 条得到下限 1001，同一读者精确计数 2205。shelf 精确命中 195。参见 [TopScoreDocCollector](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/TopScoreDocCollector.java)。下方分页使用另一份独立数据。

<a id="lucene-pages"></a>

## 在商品列表接口接入续页

[SearchPages.java](SearchPages.java) 的 `repricing` 同时跑错误和正确路径。价格以分为单位，标题用已规范化的单个词项 `scanner`，类目为 `tools`。故意先写 C 后写 B，两件都卖 200 分。

1. **写索引**　`put` 按全局唯一 SKU 替换整条文档。价格既存排序用的数值 DocValues，又存展示字段。SKU 保存原文，另按字节序排序。同一 SKU 只能有一份有效文档，所有价格使用相同币种与口径。
2. **首次请求**　用服务持有的 `SearcherManager` 创建一个 `Session`，取得一次搜索器。固定标题、类目、排序和页大小（1 至 100）。调用 `page(null)`，每页两件时查出 A、B、C，只展示 A 和 B。保存 **B 的完整 FieldDoc**，用 C 作游标会跳过 C。
3. **下一页**　调用同一会话的 `page(first.next())`。内部用 `searchAfter` 取得下一批，从同一读者取展示值。索引提交改价并刷新后，新会话看到新价格，旧会话按原顺序继续。只有 `hasNext()` 为真才继续，空游标作为输入会从头开始。
4. **重试和回收**　读取不推进共享位置。响应丢失可重放原游标，页面按请求替换，避免把两次响应都追加。单会话的读、过期检查和关闭串行。读失败时丢弃本次未完成的页，仍有效才重试。结束调用 `close()`，服务端还要定期调用 `expireIfDue()` 并移除过期会话，限制活跃数和保留时长，防止滞留旧索引段。

应用层只向客户端返回不透明句柄，在服务端绑定用户、权限、会话和游标。换搜索条件或排序要从头开始。权限变更、会话丢失、进程重启或已过期都应重新校验并明确要求重搜，不能把原游标交给最新读者。样例用内存对象表示句柄，未实现 HTTP、鉴权、跨节点续页或自动定时回收。

若必须立刻隐藏下架商品或刷新价格，放弃原快照并提示用户刷新。下单仍需另验当前状态。若目标是一次性导出 SQLite 中少量结果，见[冻结整批 ID 与标题](../../docs/scenarios/product-title-search.md#bounded-search-export)，可尽早释放读事务。

## 运行与核对

准备 JDK 21、sh、curl、`sha256sum` 或 `shasum`，在仓库根运行。[脚本](verify.sh)从 Maven Central 下载 Lucene 10.6.0 的 core 与 analysis-common，核对 SHA-256 后用 Java 源文件模式运行，退出清理临时副本。

```sh
sh labs/lucene-match-count-threshold/verify.sh
```

离线时将 `lucene-core-10.6.0.jar` 和 `lucene-analysis-common-10.6.0.jar` 放在同一目录，例如仓库外的 `../jars`，再运行 `LUCENE_JARS=../jars sh labs/lucene-match-count-threshold/verify.sh`。脚本只复制这两个文件。校验失败应换用正确版本再试。

**2026-12-22 实测**　macOS 26.5 arm64、Amazon Corretto 21.0.5、Lucene 10.6.0。联网下载和本地 JAR 两条路径均退出 0。核对以下输出，任一业务断言不符时进程失败。

```text
page=5; at least 1001 scanner hits; same reader count=2205
small shelf result relation=EQUAL_TO, count=195
mixed=[A@100, B@200] -> [D@400, A@500] duplicate=A missing=C
fresh=[C@50, B@200] -> [D@400, A@500]
pinned=[A@100, B@200] -> [C@200, D@400] hasNext=false retry=OK parallelRetries=2
cross-category=rejected expired=restart oldReaderRefs=0
abandoned=evicted releases=1
empty=0 tied=2205 pages=45 ordered=P10000..P12204
```

- `mixed` 故意把旧游标交给新读者。A 从 100 涨到 500，C 从 200 降到 50，二者跨过了原分页边界。其他数据或合并后的文档编号可能产生不同错误。
- `fresh` 从第一页重开。`pinned` 保持首次顺序和价格，第二页满两件就结束。两个线程各自重试同一游标，都得到 C 和 D。另一类目无法复用该游标。
- 用可控单调时钟推进到固定 60 秒期限，临界点前仍可读，到点拒绝并释放旧读者。访客不再请求时手动触发两次回收，只释放一次。实际接入可用 `System::nanoTime`，时限按资源预算确定。
- 另验空结果、只有一件和 2205 件同价商品。后者逆序写入，每页 49 件，逐项断言 45 页的货号及价格。真实单进程内存索引，禁用段合并以固定反例。未测生产数据、性能、分片、真实结算或搜索服务故障转移。

[场景选型](../../docs/scenarios/product-title-search.md#lucene-pages) · [IndexSearcher API](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/search/IndexSearcher.html) · [TotalHits](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/TotalHits.java) · [读者引用管理](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/ReferenceManager.java) · [官方分页测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/search/TestSearchAfter.java)

<a id="lucene-restart-pages"></a>
## 第一屏已经发出，搜索进程意外退出，下一屏还能沿用原价吗？

**解决什么业务问题？** 六件商品按价排序，B、C、D、E 同价。买家看完 A、B，后台调价并合并索引段，搜索进程又退出。重启后，他希望看到 C、D。即使最新目录也有六件，C 已降价排在 B 前面，按 B 之后继续会漏掉它。

**建议怎么使用？** 允许短时显示历史价格、能保留一份完整索引且新进程能读原磁盘时，按发布版本复制一次已提交的索引。第一页也从该副本查询。返回下一页句柄前，先在服务端保存页面边界。只需同一进程续页时用[内存会话](#lucene-pages)，无需复制整库。必须立即撤价、下架或展示最新库存时，放弃旧快照并刷新。结算总要重新检查可售状态和现价。

### 按发布版本准备副本

- 在构建索引时把 `new SnapshotDeletionPolicy(new KeepOnlyLastCommitDeletionPolicy())` 交给 `IndexWriterConfig.setIndexDeletionPolicy`。写入后先 `commit()`。取快照时要用该写入器的同一个策略实例。需要精确对应某个业务发布批次时，发布端还要串行控制提交与取快照，防止中间插入另一批提交。
- [SavedPages.publish](SavedPages.java)按 `IndexCommit.getFileNames()` 复制到同一文件系统的独立临时目录，核对提交 ID，检查各段完整性，再原子改名。失败时不得把临时目录提供给查询端。始终在 `finally` 释放写入器上的保留引用。只复制已提交数据，写入器尚未提交的近实时变化不在其中。
- 一个已发布的只读目录可以服务多个会话。每个会话的游标文件独立，查询时只打开这份目录。副本要禁止原地更新和合段。原库继续改价和回收旧提交，不影响已复制的目录。复制耗时、磁盘占用和首次查询等待都要纳入预算，大型目录宜在发布时准备好副本。

### 在搜索接口接入

下面的 `policy` 已绑定写入器，`privateDirectory` 是服务独占的本地目录，`clock` 是返回毫秒时间戳的 `LongSupplier`，例如 `System::currentTimeMillis`。示例把发布、首次搜索和恢复放在一起展示。实际由发布端保存并分配可用的 `view`，搜索请求复用它。

```java
var archive = new SavedPages(privateDirectory, clock);
var pin = policy.snapshot();
SavedPages.View view;
try {
    view = archive.publish(pin);
} finally {
    policy.release(pin);
}
var scope = new SavedPages.Scope("buyer", 7, "scanner", "tools", 2);
var first = archive.first(view, scope, Math.addExact(clock.getAsLong(), 60_000L));
// 后续请求从服务端恢复句柄，重新核对权限后构造 scope
var reopened = new SavedPages(privateDirectory, clock);
if (first.next() != null) {
    var second = reopened.resume(first.next(), scope);
    System.out.println(second.items());
}
```

1. [SearchPages.slice](SearchPages.java)共用原有查询和排序。标题使用已分析的单个词，类目精确过滤。按整数分、唯一 SKU 的 UTF-8 字节序升序排列。每页多查一件，下一页从最后一件**已展示商品**之后开始。每个 SKU 只有一份有效文档，排序值与展示值一起更新。
2. 服务端保存会话、页码、目录、提交 ID、用户、权限版本、词项、类目、每页条数、原截止时间，以及 `FieldDoc` 的文档号、价格和 SKU。评分不参与本例排序。更换查询语义、排序或字段格式时须更新 `FORMAT`，旧游标重新搜索。不能跨版本直接复用文档号。
3. 客户端只拿不透明句柄。每次请求先重新核实身份与当前权限，再用服务端查得的用户和权限版本续读。示例仅比较传入值，不实现鉴权。提交文件名和结果数都相同也不够，读取前还要把 `SegmentInfos.getId()` 与记录逐字节对应的十六进制值核对。
4. 每一页的边界只写一次。先完整写入临时文件，再用硬链接创建正式文件。并发重试时若目标已存在，仅当两份内容相同才复用。异值保留原件并报错。响应丢失时用原句柄重查，前端按页替换。不要提前推进客户端位置。
5. 读前和返回前都检查固定截止时间，沿途不能续期。到期、用户或条件变化、缺副本、错提交、游标损坏时停止本次续读。缺失文件与读写失败会抛出 `IOException`，先区分暂时故障与不可恢复的缺失。原件仍在且未过期时可用原句柄重试，否则要求从第一页重新搜。禁止静默切换到最新索引。

### 运行和核对

准备 JDK 21、sh 和支持原子目录改名、硬链接的私有临时文件系统。依赖与上文相同，使用 Lucene 10.6.0 的 core 和 analysis-common。联网需要 curl 及 sha256sum 或 shasum。预取时设置 `LUCENE_JARS` 指向两个原版 JAR 所在目录。在仓库根目录执行以下命令。

```sh
sh labs/lucene-match-count-threshold/verify.sh --restart
```

[脚本](verify.sh)先跑计数和原内存续页回归，再运行[三个 JVM 的断言](VerifyRestart.java)。前两个 JVM 在设定位置用 `Runtime.halt` 退出，脚本分别检查退出码 73 和 74。最终脚本应返回 0。

| 阶段 | 应观察到的结果 |
| --- | --- |
| 第一屏后调价，原库合并为一段并回收旧提交 | 第一屏 A、B。最新顺序 C、B、D、E、F、A。写入器的快照保留数已回到 0 |
| 第二个 JVM 并发两次读第二页 | 都是 C、D，均返回同一个第三页句柄。随后退出，调用方仍只有第二页句柄 |
| 第三个 JVM 重读第二页并翻到末页 | 仍是 C、D，再得 E、F。末页恰好两件也没有第四页 |
| 原副本移走，换入同名提交文件、同样六件的另一索引 | 两次均拒绝。另一会话尚无第三页记录，也不会从错误目录产生后续游标 |

**2026-12-23 实测**　macOS 26.5 arm64、Amazon Corretto 21.0.5、Apache Lucene 10.6.0。在线下载与本地预取均通过。下面只列新增断言输出。

```text
RESTART first=[A@100, B@200] next=2 pins=0 swappedSession=refused
RESTART live=[C@50, B@200, D@250, E@300, F@400, A@500] segments=1 oldCommitGone=true
RESTART second=[C@200, D@200] parallel=2 sameNext=3
RESTART lostReply=secondReplayed last=[E@200, F@400] hasNext=false
RESTART missing=refused sameGeneration=segments_1 sameCount=6 differentCommit=refused noSuccessor=true
RESTART changedScope=5 wrongPage=refused damaged=refused writeConflict=kept expiresDuringRead=refused expiredAt60s=both
```

另验交换同条件的两个会话文件、换页、截断、内容改变、下一页边界冲突、用户与权限版本变化、换词、换类目和换页大小。用可控时钟模拟 60 秒期限，最后 1 毫秒仍可恢复，读完恰好到期也拒绝。该策略依赖可信时间，时钟回拨未验证。

**运行边界。** 使用合成商品、同一台机器上的独立 JVM 和真实文件索引。进程退出后本地盘可读。未验证跨机接管、断电持久性、分片、真实权限服务或生产流量。CRC32C 用于发现意外损坏，不能证明文件来源。只能读取服务控制的私有文件。样例由脚本统一清理，线上应限制保留版本和会话数量，标记过期后等待在途读取结束，再回收不再被其他会话使用的目录与未发布临时文件，不能按单个用户的到期时间直接删共享副本。另见[同机共用副本的期限和回收](#lucene-shared-expiry)。

参考 [保留提交](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/SnapshotDeletionPolicy.html)、[提交文件清单](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/IndexCommit.html)、[提交身份](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/SegmentInfos.html)、[按排序继续](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/search/IndexSearcher.html)、[官方复制测试](https://raw.githubusercontent.com/apache/lucene/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/index/TestSnapshotDeletionPolicy.java)、[官方分页测试](https://raw.githubusercontent.com/apache/lucene/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/search/TestSearchAfter.java)、[目录复制](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/store/Directory.html)。

<a id="lucene-shared-expiry"></a>
## 两个顾客共用旧版商品目录，何时能删？

**解决什么业务问题？** 甲和乙同时看到 A、B。乙还想看 C、D，甲的会话已到期。若按甲的期限删除副本，乙无法继续。若每个新访客都能延长旧版寿命，促销结束后仍可能展示旧价。

**建议怎么使用？** 允许在固定窗口展示旧价、私有目录在同一台机器且读量较低时，给发布版本设一个统一的最迟可读时间。每个会话只可缩短这个期限。过期即停止交付该页，待在途读者退出后再收回磁盘。这样不用逐条计算还剩几个会话，代价是即便无人使用也会保留到版本到期，且同锁上的请求串行。

- 同一 JVM 的短会话可直接用[内存读者](#lucene-pages)。需要进程退出后续页，先看[副本与服务端游标](#lucene-restart-pages)。此处给这类副本增加共同期限和回收步骤。
- 需要即时下架、随时撤价、网络上已经发出的结果也要失效时，刷新列表并由展示端检查版本。下单时查当前价和库存。此处只检查服务端读完时刻，无法撤回已经发出的页面，也未验证跨机共享盘回收。

### 接到发布、翻页与回收任务

[RetainedCatalog](RetainedCatalog.java) 包装 [SavedPages](SavedPages.java)。所有读、发布和清理进程都要用同一私有根目录和包装接口。不可绕开它直接打开活动副本。服务端保存可信的 `Edition` 发布记录，内含随机 ID、提交身份、副本路径标识、文件名和绝对截止时间。客户端只拿分页句柄。由服务端把句柄映射回原版，每次重新核对用户权限。

下面的 `policy` 已绑定写入器并有一次已提交的商品数据。`privateRoot` 是已存在的专用本地目录，`clock` 是提供可信毫秒时间的 `LongSupplier`。本例刻意让会话请求 90 秒而发布窗口只有 60 秒。

```java
var catalog = new RetainedCatalog(privateRoot, clock);
long start = clock.getAsLong();
RetainedCatalog.Edition edition;
var pin = policy.snapshot();
try {
    edition = catalog.publish(pin, Math.addExact(start, 60_000L));
} finally {
    policy.release(pin);
}
var scope = new SavedPages.Scope("buyer", 7, "scanner", "tools", 2);
var first = catalog.first(edition, scope, Math.addExact(start, 90_000L));
// 模拟后续请求，权限未变且第一页还有下一页
var second = catalog.resume(edition, first.next(), scope);
```

1. **发布**。每版复制一次固定提交，核对提交和文件，把清单与索引一起原子改名。保留发布记录到确认回收完成。新请求通常分配新版。旧版首次搜索时取两种期限中较早者，后续页沿用原值。
2. **翻页**。从核对活动目录到关闭 Lucene 读者均持有同一把本机排他锁。锁文件放在稳定父目录，按 ID 选择 64 把锁之一，不随副本删除。撞到同一把锁的不同版本也会互斥。`LockObtainFailedException` 时稍后在原期限内有限重试，持续失败需查权限和文件系统。超时、版本不可用或权限改变时重新搜索，避免把旧位置套给新目录。回复丢失可用原句柄重读。
3. **回收**。已有清理任务按可信发布记录调用 `catalog.collect(edition)`。返回 `KEEP` 时保留整版，锁忙时稍后重试。到期取到锁后原子移到退役目录，返回 `RETIRED`。再次调用会核对清单，检查剩余的索引文件和游标文件，再逐项删除。返回 `PURGED` 后重复调用得到 `ABSENT`。未见退役记录就发现目录消失应调查，不能据此证明已按流程清理。
4. **异常**。两份目录同时存在、清单损坏、未知索引文件或链接时停止并保留现场。中途删除了部分已知文件可按原记录重试。发布未完成的临时目录、崩溃留下的临时游标文件要另行核对归属，不能扩大扫描删除范围。根目录必须仅由遵守同一约定的服务写入。

### 从仓库根复现

准备 JDK 21、sh、Lucene 10.6.0 core 和 analysis-common。在线需 curl 和 sha256sum 或 shasum。可按上文设置 `LUCENE_JARS` 预取。临时目录要支持原子改名、文件锁、硬链接及测试用的符号链接。

```sh
sh labs/lucene-match-count-threshold/verify.sh --retention
```

[脚本](verify.sh)先运行计数和单进程翻页回归，再运行[回收验证](VerifyRetention.java)。成功退出且下面五行都出现才通过。想单独复现重启流程仍用 `--restart`。

```text
RETAIN t=10s firstSession=expired shared=KEEP secondSession=[C@200, D@200]
RETAIN changedDeadline=refused remaining=1ms last=[E@200, F@400]
RETAIN t=60s otherJVM=BUSY slowReply=refused resume=refused first=refused
RETAIN released=RETIRED oldHandle=unavailable bothDirs=refused badManifest=refused unlisted=kept symlink=kept
RETAIN partialRetry=PURGED again=ABSENT newEdition=[C@50, A@100] pins=0
```

2026-12-23 在 macOS 26.5 arm64、Amazon Corretto 21.0.5、Lucene 10.6.0 上验证。合成商品，真实文件索引和本机 JVM。时钟由测试推进，未实际等待一分钟。

- 第 10 秒甲不能续页，乙仍能看到原价 C、D。到期前 1 毫秒仍可读到 E、F。尝试提前改掉发布期限会被拒绝。
- 在乙查到结果但读者尚未关闭时，把时间推进到第 60 秒并启动另一个 JVM 争用锁。回收进程拿不到锁，乙的旧价页也不再返回。新会话和原句柄都被拒。
- 释放后由新 JVM 退役旧版并退出。另测冲突目录、损坏清单、未知文件和指向新版清单的链接。排除冲突后手动删一份已知游标模拟部分清理，再由新 JVM 收尾。重复回收没有影响新版，第一屏变为 C、A。未在删除系统调用中强杀进程。

生产接入还要持久化发布记录与会话映射，限制目录数量、清理积压和读请求时长，处理异常时钟。未验证自动调度、时钟回拨、掉电、真实鉴权、分片和高并发性能。

参考 [本机锁](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/store/NativeFSLockFactory.html)、[取得锁](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/store/Directory.html)、[锁工厂源码](https://raw.githubusercontent.com/apache/lucene/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/store/NativeFSLockFactory.java)、[官方锁测试](https://raw.githubusercontent.com/apache/lucene/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/store/TestNativeFSLockFactory.java)、[原子改名](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html)、[提交文件](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/IndexCommit.html)。
