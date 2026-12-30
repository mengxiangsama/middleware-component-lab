# 仓库 SKU 清单翻页，怎样避免漏商品或混用两版数据？

**解决什么业务问题？** 仓库盘点时希望 SKU-2 排在 SKU-10 前面，同时保留 SKU-000042 和 SKU-42。两者自然排序相等，第一页末尾出现前者时，只按自然顺序查下一页会漏掉后者。即使解决并列，翻页期间在游标前新增 SKU-3 也会漏读。

**建议怎么使用？** 单仓、固定筛选、能装入内存且不频繁更新的编号清单，采用自然排序加原始编号作为次序，再让游标绑定清单版本。相同版本内每个编号恰好出现一次，默认换版就要求重读。若盘点以开始时的清单为准，可[保留上一版](#previous)继续读。

同一台机器的查询进程会重启时，可选[SQLite 持久化清单](#stored)。

同机多个进程可能乱序写入时，先看[按来源批次发布](#ordered-publish)。

## 选型与接入

- 静态清单可只用[完整比较器](../../labs/node-sku-collation-cursor/verify.mjs)续页。支持换版时用 [Catalog](../../labs/node-sku-collation-cursor/catalog.mjs)。Node.js 的 Intl.Collator 与 ICU 负责数字自然顺序，原始 ASCII 编号区分同序项。发布时先拒绝重复编号，再排序并构建位置索引。
- 在仓库查询服务为同一范围复用 Catalog。第一次请求不带游标。下一页原样回传 next 中的 generation 和 after，收到 next 为 null 时结束。客户端重试同一页应替换该页，避免再次追加。编号全程保留字符串。
- 多实例或持续高频更新时，建议在服务端保留可共享的不可变版本并规定过期时间，否则反复重读可能无法完成。这里没有实现分布式快照。若问题是复制后新编号算错，查[批量复制身份](catalog-sku-copy-identity.md)。

## 异常与恢复

同一编号集合换序重发不换版，重复编号拒绝整批并保留当前清单。默认模式下新集合一次替换，旧游标返回 409，丢弃此前各页后从第一页重读。即使内容切回原版，也不能复用旧游标。残缺游标或当前版本中不存在的编号返回 400，检查请求构造。游标不授予权限，真实接口应按仓库、筛选和授权范围隔离。排序规则变更也应换版。

## 运行与证据

仓库根运行 `node labs/node-sku-collation-cursor/verify.mjs`，无需第三方依赖。2026-12-28，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1。三次回环 HTTP 实测，原五个编号无遗漏，插入 SKU-3 后旧请求被拒，重读得到六个编号。未连接真实仓库、浏览器或数据库。[命令、完整输出及官方资料](../../labs/node-sku-collation-cursor/README.md#http-pages)

<a id="previous"></a>
## SKU换版后继续盘点，能否读完原清单？

允许看旧编号且一次盘点通常只跨一次换版时，在单进程查询服务用 `new Catalog(ids, { keepPrevious: true })`。新盘点从最新版开始，旧盘点按原游标继续。只应展示最新可用商品、下架必须立即隐藏时，仍用默认重读。两种模式都要逐次鉴权，库存和可售状态另查。

[版本选择实现](../../labs/node-sku-collation-cursor/catalog.mjs)最多持有两版编号和位置索引。SKU旧清单回收后续页返回 409，放弃旧分页结果，从首页重新加载。已扫描的实物记录应独立保存，重读后对差异做人工核对，示例只处理编号清单。

2026-12-29，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1。仓库根执行 `node labs/node-sku-collation-cursor/verify-retained.mjs`。[回环 HTTP 实测](../../labs/node-sku-collation-cursor/verify-retained.mjs)原清单 7 项、新清单 6 项，内容切回时最早游标返回 409。[接入和输出](../../labs/node-sku-collation-cursor/README.md#previous)。该模式未验跨进程共享。需要时间限制时见[限时续读](#expiry)。

<a id="expiry"></a>
## SKU旧版续页限时，怎样避免重复请求让旧编号一直可见？

若盘点只允许短暂过渡，查询服务使用 [Catalog](../../labs/node-sku-collation-cursor/catalog.mjs) 的 keepPrevious 和 previousTtlMs。有效期从新清单替换旧清单时起算，最多保留上一版。读请求和盘点清单重发不能延长旧版有效期。下架即不可见时选默认换版重读。允许一直读到下一次换版时可省略时限。

旧游标过期返回 409，客户端从首页重读。已扫实物记录独立保存，需按最新清单核对。这里限制服务端查询，不撤回客户端已经取得的页面。每次请求仍需鉴权。

[参数、命令和输出](../../labs/node-sku-collation-cursor/README.md#expiry) · [限时回环测试](../../labs/node-sku-collation-cursor/verify-expiry.mjs)。2026-12-29，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1。实测 2 秒窗口内旧页显示 SKU-4，新页显示 SKU-5。到期后仅旧游标被拒。未验跨机共享和休眠恢复。

<a id="stored"></a>
## 盘点服务重启继续翻页，怎样保留原来的顺序？

**解决什么业务问题？** 第一页末尾是 SKU-000042，第二页要从 SKU-42 开始。重启后重新生成版本会让盘点员从头读，改用数据库文本比较又会改变顺序。

**建议怎么使用？** 同机、单发布者、固定仓库和筛选条件，且允许换版重读时，用 [SQLite 存当前版本和行号](../../labs/node-sku-collation-cursor/stored.mjs)。发布端沿用[自然排序和编号次序](../../labs/node-sku-collation-cursor/catalog.mjs)，查询进程只按行号取下一页。无需跨进程时内存版更简单，换版仍想读旧页可用[单进程保留上一版](#previous)。

[接入与运行证据](../../labs/node-sku-collation-cursor/README.md#stored) · [跨进程 HTTP 测试](../../labs/node-sku-collation-cursor/verify-stored.mjs)。2026-12-31 本机 Node.js 22.16.0 与 SQLite 3.49.1 实测，发布失败保留旧页，成功换版后旧游标返回 409。未验证跨机共享。

<a id="ordered-publish"></a>
## 盘点旧清单晚到覆盖新版，怎样挡住重试？

**解决什么业务问题？** 第 11 批导入慢，等第 12 批提交后才重试。即使数据库每次只允许一个进程写，迟到批次仍可能让已下架的 SKU 重新出现。

**建议怎么使用？** 同机多个导入进程共享一个 SQLite 文件，上游能按仓库和筛选范围提供递增批号及全量清单时，使用 [publishBatch](../../labs/node-sku-collation-cursor/stored.mjs)。批号决定能否发布，清单内容决定游标是否失效。没有可信顺序时，先核对来源，或由能保证顺序的[单发布者](#stored)统一写入。不要按到达时间编号。

[接入、冲突处理和核对](../../labs/node-sku-collation-cursor/README.md#ordered-publish) · [双进程竞争脚本](../../labs/node-sku-collation-cursor/verify-publish.mjs)。2026-12-31 本机 Node.js 22.16.0、SQLite 3.49.1 实测。未验证批号生成、跨机共享或增量消息。
