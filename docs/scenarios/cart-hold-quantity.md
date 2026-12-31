# 限时购物车改量和下单，怎样避免覆盖、重复占用和误释放？

**解决什么业务问题？** 手机把同一件限时商品改到 3 件，平板稍后重发旧的「改为 2 件」。即使购物车字段一直存在、预留编号未变、倒计时也没延长，用户仍可能看到数量倒退。另一种情况是预留已结束，同一 SKU 又被加入，上一轮请求必须失效。

**建议怎么使用？** 先问加购是否实际占库存，以及是否必须证明某次请求成功。加购即冻结、预留和库存同库时，优先用 [MySQL 记录每次成功并刷新 Redis](#stock-receipt)。普通加购只增加件数、不占库存时，见[按规格版本加购与原号回放](catalog-sku-spec-resolution.md#cart-add)。该例不含限时条目的绝对改量和自动到期。只维护购物意向、允许多端编辑时，给每次新预留分配不复用的 ID，给每次接受的编辑递增版本。让客户端提交看到的 ID、版本和期望的绝对数量。Redis 脚本原子比较两个标识，只有匹配的修改才能写入，继续使用原字段截止时间。同版请求以服务端先成功者为准，冲突后展示最新数量，请用户重新确认。

## 选哪一种

| 业务约束 | 推荐入口与取舍 | 实测范围 |
| --- | --- | --- |
| 加购已冻结库存，或需查某次改量结果 | [同库库存、预留和回执](#stock-receipt)，Redis 只展示。多一次持久化，热门 SKU 有锁等待 | MySQL 8.0.46 + Redis 7.4.12，2026-12-15 联调。改量抢最后一件、漏刷新、失败回滚和过期释放 |
| 同一预留可能同时修改、重试或乱序到达 | [预留 ID 加编辑版本](../../labs/redis-cart-hold-identity/README.md#edit-revision)，每个 SKU 单独比较。调用方须保存版本并处理冲突 | Redis 7.4.2，2026-12-15。并发只成功一次，改回原数量也能拒绝旧编辑 |
| 同一预留内已保证有序，只担心到期后同 SKU 再预留 | [仅比较预留 ID](../../labs/redis-cart-hold-identity/README.md)，沿用两段值。无法阻止同一编号内的乱序覆盖 | Redis 7.4.2，2026-12-07 原验，2026-12-15 复跑并重现同编号覆盖 |
| 只要给仍存在的字段保留原期限，且另有写入顺序保障 | [Redis 8 字段期限示例](../../labs/redis-cart-field-expiry/README.md)使用 `HSETEX FXX KEEPTTL`。字段存在不足以判断预留身份或编辑版本，丢掉的期限也不会恢复 | Redis 8.4.9，2026-12-07 验证写入、保留期限与过期拒绝。未验证双端竞争 |
| 购物车已占库存，下单后谁能释放 | 同库在[单份](#order-handoff)或[整单事务](#multi-order-handoff)内交接。分库时[冻结待决](#cross-db-verdict)，建单前[直读核验](#prepare-receipt)或[经库存服务回查](#inventory-service)，[查单有歧义](#ambiguous-verdict)就推迟释放，代价是暂时少卖 | 2026-12-16，MySQL 8.0.46。同库单份及多 SKU，跨库仅单份，含回环 HTTP 查单及[双方经服务回查](#service-recovery) |
| 已进入结算，问题是旧报价能否下单 | 转到[购物车报价与下单](checkout-stock-reservation.md#购物车改数量旧结算报价不要悄悄变更)，按购物车整体版本校验，已受理同键重试回原单 | [MySQL 8.0.46 独立实验](../../labs/mysql-cart-quote-revision/README.md)，2026-12-10。未与本 Redis 示例联调 |

<a id="stock-receipt"></a>
## 改量会冻结库存，怎样查清上次成功没有？

同一件商品从 1 件改到 3 件，后来另一端减到 2 件。仅看当前值无法还原前一次操作。**查原请求回答当时是否成功，读当前预留回答现在占几件。**

1. 库存服务使用[库存、预留、成功回执表](../../labs/mysql-redis-cart-hold/schema.sql)。加购或改量调用 [change](../../labs/mysql-redis-cart-hold/hold.py)，传服务端核验的会员、SKU、请求号、预留号、预期版本和绝对数量。先锁 SKU，再核对成功回执。同键原参直接返回原结果，换参数拒绝。新改量按差额扣还库存，原期限不变，写回执失败整笔回滚。
2. 提交后调用 `refresh` 重读最新预留，修复 Redis 展示。客服只查证时从主库用 `lookup` 按会员、SKU 和原请求号取回执，未查到时结果仍可能在途。要继续提交同一意图时才保持原键原参有界重试。成功回执可以比当前版本旧，拒绝类结果不留回执。迟到编辑在拿锁后按数据库时间重新判断期限。
3. 字段消失并不会归还库存。补扫按原预留号调用 `release_due`，只释放仍匹配且已到期的数量。重新预留后，旧释放和旧回执都不能改变新预留。下单沿用原冻结，避免再扣一次。见[同库移交](#order-handoff)和[跨库单份预留的独立验证](#cross-db-verdict)，后者尚未串联这里的 Redis 展示。

从仓库根运行[联调脚本](../../labs/mysql-redis-cart-hold/verify.sh)。macOS arm64 需 Python 3 和 pip、C 编译工具、make、curl、tar、shasum。详见[依赖、返回值和结果](../../labs/mysql-redis-cart-hold/README.md)与[逐项断言](../../labs/mysql-redis-cart-hold/verify_cart.py)。

```sh
sh labs/mysql-redis-cart-hold/verify.sh
```

两名会员争加最后一件只接受一次。旧回执为 3 件第 2 版，重建展示为 2 件第 3 版。另一 SKU 到期后补扫仅归还一次 4 件。仅在测试中主动跳过刷新和丢弃调用结果，未制造提交断线或验证生产调度。

## 只维护 Redis 字段时怎样接入

1. **预留创建端**把限时 SKU 放在所属购物车的 Hash 字段中。字段值如 `R2|1|1`，依次是预留 ID、数量和版本。由服务端确定用户归属、数量边界和原始截止，读接口一起返回数量、预留 ID 和版本。普通商品使用自己的字段。
2. **修改接口**核验归属后调用 [update_hold.lua](../../labs/redis-cart-hold-identity/update_hold.lua)，传购物车键以及 SKU、预留 ID、新数量、读到的版本。脚本读取旧值和绝对毫秒截止，比较成功后写新值，并将字段期限恢复到原时刻。所有修改路径都必须遵守同一协议。
3. **客户端**收到 `UPDATED` 后刷新。版本冲突或响应不明时重读，禁止自动套用新版本重发旧意图。值相同无法证明是哪次请求写入。预留失效时停止编辑，需要重新预留就走创建流程。详见[状态处理与核对命令](../../labs/redis-cart-hold-identity/README.md#edit-revision)。

## 单 Redis 运行与验收

macOS ARM64，准备 Python 3.9+、C 编译工具、make、curl、tar、shasum。从仓库根运行[隔离构建脚本](../../labs/redis-cart-hold-identity/verify-macos.sh)，或使用教程中已有的本地二进制命令。

```sh
sh labs/redis-cart-hold-identity/verify-macos.sh
```

[验证脚本](../../labs/redis-cart-hold-identity/verify.py)在本机随机回环端口运行 Redis，逐次核对值和字段截止。旧协议重放后从 3 件倒退到 2 件。新协议下两端只接受一次，版本变 2。后续改回 1 件时版本为 3，初始版本仍被拒绝。另一次修改已执行但客户端未读回复，重试不能覆盖后续的 6 件。核对[关键输出和环境](../../labs/redis-cart-hold-identity/README.md#edit-revision)。

**边界**　此单 Redis 路径只保护已有字段，不处理库存冻结与持久回执。两种路径都未验证跨商品事务或故障切换后的版本回退。提交订单是否能扣库存要看[实际结算事务](checkout-stock-reservation.md)。

<a id="order-handoff"></a>

## 已冻结的件数进入订单：转归属，不重复扣减

**解决什么？** 已占 3 件的购物车下单时不能再扣，也不能让超时扫描归还订单已接管的件数。

**怎么用？** 同库时，在库存 SKU 锁内用原预留 ID、版次、件数和期限重新校验，写订单预留并关闭购物车占用。原请求早已受理则回原结果。锁等待跨过截止的新结算拒绝，原购物车扫描才可释放。Redis 只展示，不参与最终裁决。

[MySQL 实测与命令](../../labs/mysql-redis-cart-hold/README.md#order-handoff) · [事务](../../labs/mysql-redis-cart-hold/handoff.py) · [竞争断言](../../labs/mysql-redis-cart-hold/verify_handoff.py)。单 SKU、同库；未进行跨库或本步骤的 Redis 联调。加购并未预留时，用[下单条件扣减](checkout-stock-reservation.md)，不要硬套这个转归属方案。

<a id="multi-order-handoff"></a>

### 结算包含两份预留，一份失效则整单不转

同库时使用固定 SKU 加锁顺序，拿齐锁后才决定所有预留是否有效。建单与每行移交放在同一事务，第二行失败则连订单头和第一行的变更都回滚。按整单原请求键和规范行集合重试，倒序同内容仍是同一单。[运行与结果](../../labs/mysql-redis-cart-hold/README.md#multi-order-handoff) · [事务](../../labs/mysql-redis-cart-hold/multi_handoff.py) · [第二行故障与到期断言](../../labs/mysql-redis-cart-hold/verify_multi_handoff.py)。仅实测同库，不代表跨库交接。

<a id="cross-db-verdict"></a>

### 库存与订单分库，未知结果先保留待决冻结

准备回执锁定原占用，订单库同事务落「建单与提交裁决」或「禁止迟到建单的撤销裁决」。库存只据此完成接管或归还；查无、读失败或购物车倒计时结束都不是裁决。实测两台独立 MySQL 实例，不含生产服务认证、跨服务消息或断线。[命令、状态分账与范围](../../labs/mysql-redis-cart-hold/README.md#cross-db-verdict) · [同号裁决与恢复](../../labs/mysql-redis-cart-hold/bridge.py) · [双实例断言](../../labs/mysql-redis-cart-hold/verify_bridge.py)。

<a id="prepare-receipt"></a>

### 购物车冻结还没提交，分库订单先收到了请求

**先核对已提交的准备凭证。** 同库沿用[本地事务](#order-handoff)。分库且允许查库存主库时，订单服务首次建单或撤销前，按预留号回查待决记录，逐项核对操作号、会员和数量。多一次读取，可以挡住随后回滚的冻结。尚未准备或读失败就等待，参数冲突转核查。重试先查订单主库已有裁决，防止库存已移交后把合法重发误判为未准备。

前提是待决预留不可改量，只有订单裁决可以结束冻结。核验后仍可能碰到同号撤销，锁内服从已提交的决定。2026-12-16 在 Mac 用两套 MySQL 8.0.46 验证，过早请求留下 0 笔订单和 0 条裁决，撤销抢先提交也未误建单。直读版仅覆盖单份预留。服务身份见[库存接口实测](#inventory-service)，多库存库整车原子交接未验。

[命令与前后对照](../../labs/mysql-redis-cart-hold/README.md#prepare-receipt) · [订单入口](../../labs/mysql-redis-cart-hold/bridge.py) · [回环 HTTP 与回滚](../../labs/mysql-redis-cart-hold/verify_bridge_http.py) · [双连接争用同一裁决](../../labs/mysql-redis-cart-hold/verify_bridge.py)。

<a id="inventory-service"></a>

### 订单服务不能直读库存库，怎样核验购物车冻结？

**让库存服务查自己的主库。** 订单服务按原操作号找已有裁决。首次建单或撤销时，用双向 TLS 访问库存服务。库存服务确认调用方是获准回查的订单服务，只返回已提交的待决记录。订单端还要逐项核对预留号、操作号、会员和数量。即使 HTTP 返回 200，内容不符也不能建单或撤销。

同库优先[本地事务](#order-handoff)。允许跨库读时可用[直接回查](#prepare-receipt)，少一次服务调用。接口方案可以把库存库连接留在库存侧，但要管理服务身份、超时和库存暂不可售的风险。证书或权限问题先排查授权。查无记录或服务停机就保留冻结，限次退避后按原号重试。交接已完成时以原裁决为准。

2026-12-16，Mac 上两套 MySQL 8.0.46 与回环 HTTPS 联调。停机时保留 5 件，恢复后仅 1 笔订单占用 3 件，另 2 件释放。本步骤仅验证订单向库存回查单份预留，反向仍直读订单库。若两端都不能跨库读，见[分页查单与恢复](#service-recovery)。未验两库原子交接、生产权限或证书轮换。

[命令与两库结果](../../labs/mysql-redis-cart-hold/README.md#inventory-service) · [库存接口与订单客户端](../../labs/mysql-redis-cart-hold/inventory_https.py) · [共用裁决](../../labs/mysql-redis-cart-hold/bridge.py) · [身份、停机与恢复断言](../../labs/mysql-redis-cart-hold/verify_bridge_mtls.py) · [启动脚本](../../labs/mysql-redis-cart-hold/verify-handoff.sh)。

<a id="service-recovery"></a>

### 库存服务也不能直读订单库，怎样补扫待决冻结？

**由订单服务提供按原操作号查裁决的只读接口。** 订单查库存与库存查订单都使用双向 TLS，各自访问自己的主库。库存先读一页待决预留，查单后再锁原行核对。查无结果或服务不可用就保留冻结，授权失败先排查权限，不能按到期时间猜成已撤销。

待决集合会随着处理缩小。每页按预留号升序，从上一页**最后扫描的编号**继续，避免跳过已撤销的下一条。下一遍从头复查。2026-12-16，Mac 上两套 MySQL 8.0.46 与回环 HTTPS 实测，第一页有一笔待决、一笔转订单，按偏移量查第二页为空。按编号继续则找到该释放的 2 件。首笔后续撤销后，重放仍仅 1 笔订单占用 3 件、释放 3 件。

同库可用[本地事务](#order-handoff)，只有订单端不能跨库读时可用[单向回查](#inventory-service)。两条服务链路需另外管理证书、授权和超时。这里验证的是单份预留的分页恢复，未验证证书轮换、多进程自动调度或整车跨库原子交接。

[命令与结果](../../labs/mysql-redis-cart-hold/README.md#service-recovery) · [库存补扫和订单接口](../../labs/mysql-redis-cart-hold/order_https.py) · [双向查询与分页断言](../../labs/mysql-redis-cart-hold/verify_bridge_recovery.py) · [证书与服务夹具](../../labs/mysql-redis-cart-hold/verify_bridge_mtls.py) · [运行入口](../../labs/mysql-redis-cart-hold/verify-handoff.sh)。

<a id="cross-db-http-recovery"></a>

### 跨库建单回包丢失，用原号查权威裁决

建单请求前后都可能断线，空应答不能区分“还没建单”和“已提交”。到期未处理的冻结仍保留；HTTP 查询截断或裁决内容不符同样不释放。补查原操作号，核对原预留、会员及数量后，明确提交才转订单占用，明确撤销才释放。在单库时优先沿用[原有同库移交](#multi-order-handoff)，避免不必要的待决流程。

[运行与业务核对](../../labs/mysql-redis-cart-hold/README.md#cross-db-http-recovery) · [运行入口](../../labs/mysql-redis-cart-hold/verify-handoff.sh) · [HTTP 客户端判定](../../labs/mysql-redis-cart-hold/bridge_http.py) · [回环故障验证](../../labs/mysql-redis-cart-hold/verify_bridge_http.py) · [两库裁决事务](../../labs/mysql-redis-cart-hold/bridge.py)。两套真实 MySQL 与回环 HTTP；不是生产网关或支付测试。

<a id="ambiguous-verdict"></a>

### 分库查单同时说已提交和已撤销，库存能退吗？

**先保留冻结。** 此处撤销是订单库决定不为本次操作建单，已建单后取消另见[关单与库存归还](order-unpaid-timeout.md)。一份 HTTP 200 回包里出现两次 `decision` 或数量，即使值相同也不能据此改账。在原始 JSON 解码时拒绝重名，按原操作号向订单主库补查。查到唯一、匹配的提交才转订单占用，明确撤销才归还。持续异常会占用可售额度，应告警并人工对账。已误放的库存需另查有无再次售出。

| 当前情况 | 操作与边界 |
| --- | --- |
| 同一份建单请求出现两次决定 | 示例在写裁决之前返回 400。修复报文，先核对原号，不能据此认为先前的尝试已撤销。 |
| 两次独立请求，同号同内容 | 读取同一裁决，重复恢复不再扣还。已做决定后，相反请求也不能翻转结果。 |
| 查单字段重名，或字段唯一但预留数量不符 | 前者返回 `WAIT`，后者返回 `CONFLICT`。两者都不放库存，后者需核查原预留和请求参数。 |

2026-12-16 在 Mac 用双 MySQL 8.0.46 和回环 HTTP 验证。执行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-http`，核对 5 件待决、1 件已释放，重查后订单占用 3 件、已释放 3 件。仅覆盖单份预留，未验多 SKU 跨库或生产网关。[前后结果和接入](../../labs/mysql-redis-cart-hold/README.md#ambiguous-verdict) · [解码与补查](../../labs/mysql-redis-cart-hold/bridge_http.py) · [双向故障与重试断言](../../labs/mysql-redis-cart-hold/verify_bridge_http.py)。

<a id="redis-watch-sku"></a>

## 同一购物车的两个设备改不同 SKU，为什么也被判为冲突？

**解决什么问题？** 同一个 Redis Hash 上的 WATCH 关注整个键。B 改了另一个商品，A 的改量也可能因 WATCH 而取消。

**建议怎么使用？** 想保留 Hash 就继续在 Lua 内按字段核对预留身份和版本。如果独立改量多、无需多 SKU 原子写，考虑每 SKU 一个有期限的键。WATCH 只守当前商品，仍须校验预留号和编辑版本；`SET XX KEEPTTL` 只替换已有值并保留期限。

[配置、运行及边界](../../labs/redis-cart-hold-identity/README.md#watch-scope) · [编辑代码](../../labs/redis-cart-hold-identity/watch_edit.py) · [真实 Redis 对照](../../labs/redis-cart-hold-identity/verify_watch.py)。拆键后不同 SKU 都写成，同 SKU 与换预留后旧请求仍受保护；未验集群和实际库存。

<a id="revision-limit"></a>
## 改量版本传 true 为什么能改第一版？到顶后能归一吗？

在请求转换前保留原始类型，Python 中 True 和 1 比较相等。每 SKU 独立键的 [WATCH 编辑](../../labs/redis-cart-hold-identity/watch_edit.py)只接受范围内的整数版本，先校验再比较。Hash 方案在调用端也要先校验再转字符串。两者达到上限都停止改量，避免绕回旧版使迟到请求生效。

[运行及证据](../../labs/redis-cart-hold-identity/README.md#revision-limit) · [双路径断言](../../labs/redis-cart-hold-identity/verify_watch.py)。2026-12-26 单机 Redis 7.4.2 实测，未验实际库存冻结，涉及扣库存时看[同库回执](#stock-receipt)。

<a id="watch-unknown"></a>
### 购物车改量回包丢失，还能重试吗？

独立 SKU 键的 [WATCH 改量](../../labs/redis-cart-hold-identity/watch_edit.py) 返回 UNKNOWN 时先读当前预留。允许重试时保留原 ID、版本和目标数量，禁止自动跟进新版覆盖别人的修改。需证明下单占用结果时走[库存回执](#stock-receipt)。2026-12-30 Redis 7.4.2、redis-py 5.2.1 [断线与并发对照](../../labs/redis-cart-hold-identity/verify_watch.py)实测提交后断线读回 5 件，旧版重试被拒，期限未延长。见[运行与证据](../../labs/redis-cart-hold-identity/README.md#watch-unknown)。限单机回环客户端注入故障，未验故障转移。

<a id="remove-hold"></a>
## 旧页面删除购物车误删重加商品

**解决什么业务问题？** 购物车移除和改数量同时提交，或用户删后又加回同款时，迟到的删除请求不应抹掉新操作。

**建议怎么使用？** 只记录限时购物意向时，在删除接口调用 [Redis Lua](../../labs/redis-cart-hold-identity/remove_hold.lua)。同时匹配用户看到的预留 ID 和版本再删除该字段。只改件数用原改量脚本。涉及真实冻结或必须证明哪次操作成功时，参考[库存与回执](#stock-receipt)，另行实现库存释放事务。

同版先成功者生效。回包丢失后只用原参数重试，发现已改量或重加时刷新页面，由用户重新确认。[竞争测试](../../labs/redis-cart-hold-identity/verify_watch.py) · [运行与证据](../../labs/redis-cart-hold-identity/README.md#remove-hold)。2026-12-31，Redis 7.4.2 单机两连接验证，未验真实库存释放或集群切换。
