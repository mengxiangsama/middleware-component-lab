# 购物车改量占用真实库存，丢了回复怎么查？

**解决什么业务问题？** 用户从 1 件改到 3 件，服务已扣掉最后 2 件可用库存，但页面还显示 1 件。后来另一端又改成 2 件。客服要确认第一次是否成功，页面要显示现在的 2 件，库存也只能占 2 件。

**建议怎么使用？** 库存、预留和回执能放在同一个 MySQL 库时，把三个写入放进同一事务。只把 Redis 用作可重建的展示层。重试返回当时受理的结果，刷新展示重新查当前预留。仅保存购物意向时可以省去库存和回执表，参见[限时购物车的几种选择](../../docs/scenarios/cart-hold-quantity.md)。

## 接入与判断依据

1. 在库存服务建立[三张表](schema.sql)。每次变更先锁该 SKU 的库存行。所有入口遵循同一顺序，单 SKU 内串行。示例单租户，会员身份来自服务端鉴权。服务端分配不复用的预留号，确定初始期限。本例对同一会员、同一 SKU 只允许一条 `active=1` 的预留。已释放行用 `NULL` 留档，仍保留主键和回执。
2. 在加购和改量接口调用 [change](hold.py)，传空闲连接、SKU、会员、请求号、预留号、看到的版本和目标绝对数量。版本 0 表示创建，首次版本为 1，目标数量 1 到 1000。请求号是 1 到 64 字节的业务标识，同一会员和 SKU 内唯一。后续重试保持原请求号与原参数。用新连接处理提交结果不明的重试，避免嵌套调用覆盖外层事务。
3. 客服只查结果时，用主库的独立自动提交连接调用 `lookup(conn, 42, 7, b"edit")`。返回当时的成功记录，按原预留号、版本与目标数量核对。返回 `None` 只表示此次未读到成功回执，原事务可能还在运行。查询不创建预留、不重试写入、不填缓存。
4. 改量事务在锁内先核对成功回执，命中则不再扣库存。新编辑须核对当前预留号、期限和版本。把可用数减去“目标数量减旧数量”，负差量即归还。数量、版本、原绝对截止和回执随库存一起提交。校验时间取自拿锁后的独立数据库语句，判定的是受理时刻，提交仍可能跨过截止。部署时固定数据库会话时区并校准两端时钟。
5. 提交后再调用 [refresh](hold.py)。它在独立事务内按同一顺序拿锁、重读最新状态，以 `cart:view:<会员号>` 为 Hash 键、SKU 为字段，写入 `预留号|数量|版本`，用 `HPEXPIREAT` 恢复原截止。失效时删除展示字段。即使是旧请求重放也只能触发重新读取，禁止把回执中的旧数量写回。展示层使用独立键，不能同时接入直接改 Redis 的编辑脚本。
6. 由库存服务按 `(active, expires_ms)` 扫描到期候选，按 SKU、会员和预留号逐个调用 [release_due](hold.py)。锁内重查是否仍是那次预留且已到期，按最后一次接受的数量归还、关闭记录。同一候选重复处理返回 0。到期后未扫期间仍占库存，同一会员重新加购会被拒绝。可先触发核对归还，再重新申请。生产扫描需要持续推进并处理失败项。

| 接口结果 | 调用方处理 |
| --- | --- |
| `ACCEPTED` / `REPLAY` | 返回该次成功回执，含预留号、原版本、目标数量、接受版本、原截止。旧预留已经释放也可能查到历史成功，不能当成当前仍有货。 |
| `KEY_CONFLICT` | 同键换预留号、版本或数量。拒绝覆盖历史，排查请求号复用。 |
| `VERSION_CONFLICT` / `STALE_HOLD` / `HOLD_CONFLICT` / `EXPIRED` | 重读当前预留，确认用户意图。不得替旧请求自动套上新版或新预留号。 |
| `INSUFFICIENT` | 保持原数量。拒绝结果不留回执，后来重新请求时可以有不同结果。 |
| 数据库报错或提交结果不明 | 弃用异常连接，以相同标识和参数在主库有界重试。不要仅因响应超时自行加回库存。 |
| 展示缺失、拒写或响应不明 | 先按主库回答，再按会员和 SKU 重刷。脚本预检到期和清理权限，不能依靠 Lua 运行时错误自动回滚。 |

## 运行与核对

在仓库根用非 root 账户运行。实测 macOS 26.5 arm64、Python 3.13.7 和 pip、C 编译工具、make、curl、tar、shasum。需要访问官方发行站和 PyPI。无需已有服务或 Docker。

```sh
sh labs/mysql-redis-cart-hold/verify.sh
```

[入口](verify.sh)复用[临时构建与下载](../redis-mysql-shipment-trim-recovery/isolated-env.sh)、[MySQL 启动器](../mysql-commission-settlement/verify.py)和 [Redis 启动器](../redis-mysql-shipment-trim-recovery/verify_trim.py)。默认核对发行包摘要，在临时目录准备 MySQL Community 8.0.46、PyMySQL 1.1.2 和 Redis 7.4.12，两个服务只使用随机回环端口。也可设置 `LAB_MYSQL_MAC_ROOT`、`LAB_PYMYSQL_DIR`、`LAB_REDIS_SERVER`、`LAB_REDIS_CLI` 指向对应版本的安装根、驱动目录和两个本地程序，仍只创建隔离实例。

[业务断言](verify_cart.py)在实例关闭前反复核对可用数加全部活动预留数量等于总数，核对预留身份、版本、回执条数、Redis 值和绝对截止。2026-12-15 联调输出如下，`3@2` 表示 3 件、第 2 版。须退出码为 0，且最后出现 `temporary instance removed`。

```text
PASS MySQL 8.0.46 InnoDB + Redis 7.4.12 + PyMySQL 1.1.2
PASS create: 5 = 2 free + 1 + 2 held; wrong member and oversize edit rejected
PASS receipt insert failure: stock, quantity, revision and receipt count rolled back
PASS read-only lookup: 3@2 after commit; rollback, other member, SKU and case return no row
PASS denied expiry: old display and TTL preserved; repaired from MySQL
PASS missed refresh: Redis 1@1, MySQL 3@2; replay returns 3@2, changed payload refused
PASS decrease: 1 returned; old receipt 3@2, rebuilt display 2@3, original deadline
PASS last unit: 2 observed lock waits, 1 accepted, 1 insufficient, 5 held, 0 free
PASS waited past deadline: EXPIRED; Redis empty while MySQL still holds 4
PASS sweep: returned 4 once; old release and 4@2 replay leave new hold 202 at 1@1
```

- SKU 42 初始总量 5。真实触发器在写回执时抛错，前两笔写入随事务一起撤销。重新提交后主动丢弃调用结果、跳过刷新，再从另一连接按原键查询。测试实例临时撤销到期写权限，确认旧展示保留原期限。恢复权限后重刷，减量时再删缓存，重放历史回执也只展示新版。最后让两位会员同时多要 1 件，观察到两个连接都在等测试锁，放锁后核对两种合法赢家之一。
- SKU 55 从 1 件增加到 4 件。另一编辑在到期前已进入锁等待，过期后拿锁被拒。Redis 字段消失时库中仍只有 2 件可用。补扫归还 4 件后回到 6，新预留 1 件后剩 5。重复释放旧预留和查询旧回执均不影响新预留。

**边界**　单库单 SKU，Redis 可以短暂落后。刷新持有库存锁等待 Redis，热点 SKU 要评估超时和吞吐。没有跨系统原子提交，缓存请求超时、网络乱序或故障切换后仍需重新核对。未制造真实提交断线，未验证自动刷新任务、长期回执清理、掉电、多库库存服务、支付或下单接管预留。不能把本例已冻结的数量交给独立的下单示例再次扣减。

**官方依据**　[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [8.0.46 事务用例](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/innodb.test) · [锁等待观测](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html) · [唯一索引和 NULL](https://dev.mysql.com/doc/refman/8.0/en/create-index.html) · [Redis 7.4.12 字段过期测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/hash-field-expire.tcl) · [HPEXPIREAT](https://redis.io/docs/latest/commands/hpexpireat/) · [Lua 权限与错误处理](https://redis.io/docs/latest/develop/programmability/lua-api/)。

<a id="order-handoff"></a>

## 已冻结 3 件，下单只接管原占用

**解决什么？** 总库存 5，购物车已冻结 3，可售只剩 2。用户下单不能再扣 3，也不能让购物车超时任务把已经移交给订单的 3 件放回。反过来，等锁超过冻结期限的新订单不能继续用旧预留。

**怎么用？** 购物车、库存与订单在同一个 MySQL 时，在同事务内把原预留的归属从购物车移到订单。先锁具体 SKU，按会员和原订单请求键看是否已完成；新请求重新核对预留 ID、版次、数量和数据库当前时间，再写订单预留、关闭购物车的活跃标记。移交不改可售量。过期归还走同一个 SKU 锁，只归还仍属于购物车且已到期的原预留。

1. 结算服务从认证会话取会员，服务端报价保存这次确认的预留号、版次及数量。请求键区分一次意图；原键换内容拒绝，收到不明确响应直接用原键和相同内容确认。旧购物车编辑回执只证明编辑成功，不能用于恢复订单。
2. 新提交读活跃预留，并在拿锁后另发一个取数据库时间的语句。截止时间等于当前即过期。旧报价失效重新确认，不换成当前购物车里的其它预留。示例用「每 SKU / 会员」请求范围、单一 SKU、整份占用移交；正式多行订单要固定锁顺序，把订单头、完整指纹和所有预留归属一起提交。
3. 原子提交后刷新 Redis 展示，但 Redis 异步消失不负责库存归还。提交前失败回滚，购物车仍持有原件数；成功后，订单关单应由独立的订单预留流程归还，不能复用购物车超时路径。分库时这个锁不保护另一个权威源，需要另外设计状态交接与恢复协议。

[原购物车表和改量](schema.sql) · [订单预留表](handoff.sql) · [原子归属转移](handoff.py) · [实测断言](verify_handoff.py)。从仓库根执行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh`。使用普通用户，需 Python 3、pip 和 curl。Linux x86_64 需 dpkg-deb、sha256sum，macOS arm64 需 tar、shasum。复用官方 MySQL 校验与回环临时实例，**本步骤没有运行 Redis**，与上方改量的组合证据分开。

2026-12-16，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。在 Performance Schema 核实真实行锁等待：下单先移交时，可售/购物车/订单为 2/0/3，超时扫描等待后归还 0；结算等锁跨过截止时，不建订单，仅由扫描归还一次至 5；重新冻结后旧请求不动新预留。另验旧版、原请求重试与改量冲突、转移回滚后恢复。未测多 SKU、支付、真实断线、线上 Redis 刷新、订单关单或跨库交接。

参考：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [行锁等待](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html) · [时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [8.0.46 官方源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。

<a id="multi-order-handoff"></a>

## 两个 SKU 都已冻结，第二件失败也不能留下半张订单

**解决什么？** 顾客确认两件已冻结商品。SKU 1 仍有效，SKU 2 的版次变化、等锁过期或第二行插入失败时，不能让第一件先转给订单并留下半单。

**怎么用？** 同库下单把整单和所有预留移交放进一次 InnoDB 事务。先锁买家结算根并查原请求，按 SKU 主键固定顺序锁库存和原预留；所有锁拿齐后另取一次数据库时间。全部仍有效才落一张订单头和整组订单行，关闭各购物车占用，可售库存不变。

1. 服务端用认证会员与原请求键查订单，比较已保存的规范行集合。示例只支持每 SKU 一行；换行顺序是同内容，换件数或预留是冲突。如果实际承诺还绑金额、优惠券或地址，指纹也必须覆盖这些字段。生产接入用统一下单路径，不让旧单 SKU API 和新多 SKU API 对同一请求分别建单。
2. 统一「买家根 → SKU 升序 → 预留」拿锁。修改/超时路径保持先锁 SKU 再改预留，不从持有 SKU 的路径反向拿买家根。排序降低死锁风险，不保证所有表和操作永不死锁。发现业务冲突返需确认的 SKU；SQL 错误整单回滚，才允许按原键重试。
3. 只移交，不重新扣库存；未冻结商品与跨库订单不可套用。若还有跨库预留，先按恢复规则划分权威归属，不把这份同库结果当作补偿协议。下单后关单、Redis 展示刷新、券与支付未联调。

运行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --multi`；不加参数为单 SKU 回归；依赖见上节。[表结构](multi_handoff.sql) · [事务代码](multi_handoff.py) · [真库断言](verify_multi_handoff.py)。

2026-12-16，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。第二行过时与第二个明细被数据库拒绝均留下零订单零明细，两个原冻结都在；成功后每个 SKU 可售/购物车/订单为 3/0/2，倒序同内容回原单。观测到第二 SKU 的真实行锁等待，跨到期后不新增订单或明细；归还仍由到期处理且只做一次。未测全量并发压力或故障转移。参考 [InnoDB 如何减少死锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-deadlocks-handling.html)。

<a id="cross-db-verdict"></a>

## 库存和订单分库：订单结果未明，别按购物车倒计时放回

**解决什么？** 库存服务已把 3 件锁给一次结算，另一数据库可能已建单但调用还没返回。仅因原购物车过期或暂时查不到结果就归还，这 3 件可能同时被卖给别人。相反，确认撤销后还要能恢复可售。

**怎么用？** 单库仍优先使用上方短事务。必须分库时，购物车预留先持久变成「移交待决」，冻结绑定不可复用的原操作号、原预留、会员与数量。订单库负责不可逆的提交或撤销裁决；库存只按原操作的权威裁决完成接管或归还，待决、查无或查询失败都不自动释放。

1. **库存先准备**：锁原预留，确认仍属于该会员且未过期，再持久写入待决标记。原购物车扫尾只能处理普通未移交的过期预留。在生产服务间传可信准备回执，而非把客户端所给预留 ID 当凭证。
2. **订单再裁决**：用同一个操作号及一致载荷，订单库将订单和提交裁决一起写入；撤销先写永久的拒绝记录，阻止迟到的提交。反向请求不能翻转已决定的结果。不能用查无记录代替撤销，也不能按缓存/延迟副本判断。
3. **库存恢复**：后台用原号查订单主库。只接受完全匹配的裁决，再以库存行锁把待决转为订单占用或可售。确认撤销后，本例直接归还；若业务要转回仍有效购物车，需要单独定义期限和授权。重试同裁决不重复归还。未知期间库存会继续被占，应告警、补扫或人工核查，不为了可用性静默放回。
4. **边界**：该步骤是单份预留的裁决与恢复，不是 XA 或生产级跨库框架。单份准备凭证已有[主库回查实测](#prepare-receipt)，接入还需服务认证、可靠触发、最大保留与人工处置；在仍可能重放的窗口内不可删除裁决记录。示例用状态分账核对数量，未联调实际库存扣减、下一次下单抢购、Redis、实际网络断线、支付或主从切换。

执行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge`，环境依赖同上。脚本启动两个独立的 MySQL Server，验证不同端口与 server UUID；跨侧不能在本地事务写对方表。[交接与裁决](bridge.py) · [两库测试及表结构](verify_bridge.py)。

2026-12-16，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、两个 MySQL 8.0.46。真实期限到达：未准备 1 件释放，待决 5 件不释放；没有裁决就等待。先后以两个新数据库连接恢复，提交的 3 件保留为订单占用，主动撤销的 2 件归还；连同先释放的 1 件，可售 3、订单 3。晚撤销不能翻转提交，晚建单不能翻转撤销，载荷不匹配拒绝，反复恢复不改变结果。这里只跳过即时处理并重新连接，非模拟掉电或测试网络分区。[MySQL 事务提交](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

<a id="cross-db-http-recovery"></a>

### 建单接口断线，库存不能据此认为已撤销

**解决什么问题？** 在库存库已经冻结后，建单回包丢失。请求可能还没执行，也可能订单库已经提交。若按购物车倒计时或空回包释放，已提交的订单可能没有库存。

**怎么用？** 用同一个不可变的操作号和原预留号、会员、数量对接。准备成功才发起订单服务调用；订单侧事务同时提交订单及裁决，或持久拒绝该操作。库存恢复任务只查询订单权威主库的原操作号：404、超时、截断、未知和待决继续保留冻结；有可核对的提交转订单占用，有可核对的撤销才释放。原号对得上但业务载荷不同仍待核查，不能替换库存账。无权威裁决时要有预警及补查；任何授权撤销得写明确终态并挡住迟到建单。不能用“等够了”当授权。

| 时序 | 观察到的业务状态 |
| --- | --- |
| POST 在裁决前切断 | 查原号不存在。已超过购物车期限，原 3 件还是 FENCED；另一个未准备的 1 件正常释放。 |
| 同号重试提交 3 件、另操作撤销 2 件，两次回包均断开 | 两个终态在订单库存在，库存库尚未应用，5 件仍保留。 |
| 查询撤销时返回截断的 HTTP 正文 | 保留 2 件，不因响应头是 200 即释放。查询载荷不符也不改库存。 |
| 重新连接查完整裁决 | 3 件只转一次订单占用，2 件只释放一次；最终订单占用 3、可释放结果 3（含普通到期的 1）。迟到相反请求返回已有裁决。 |

```sh
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-http
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge
```

2026-12-16（北京时间），OpenAI 托管 Debian 13 x86_64、CPython 3.12.16/PyMySQL 1.1.2、两个独立 MySQL 8.0.46/InnoDB＋回环 TCP/HTTP。[客户端判定](bridge_http.py) · [SQL 状态转换](bridge.py) · [服务端断线实测](verify_bridge_http.py) · [运行脚本](verify-handoff.sh)。HTTP 仅是隔离测试用的内网契约，不带生产鉴权或加密；[准备凭证绑定](#prepare-receipt)已另验，实际部署还要做服务身份校验和超时退避，并校验主库一致读。未测 Redis、支付、真实网关与负载、多 SKU 跨实例、主从切换、真实可售数量再次分配或长期扫尾。参照 [MySQL COMMIT](https://dev.mysql.com/doc/refman/8.0/en/commit.html)、[Python HTTP 客户端](https://docs.python.org/3.12/library/http.client.html)。

<a id="ambiguous-verdict"></a>

### 查单 HTTP 200 里出现两个相反的决定

**解决什么业务问题？** 冻结 3 件后订单已经提交，查单回包却在 `"decision":"COMMIT"` 后又写了一次 `"decision":"ABORT"`。如果直接取最后一个值，库存就会被错误释放。反过来，已经撤销的 2 件也可能被记到不存在的订单上。

**建议怎么使用？** 同库优先用[本地事务](#order-handoff)。必须分库时，在接收原始字节的第一处检查字段唯一性。库存服务继续按[原号查裁决](#cross-db-verdict)，用暂时保留冻结换取核查时间。

1. 示例假定调用方可信。[do_POST](verify_bridge_http.py) 先检查字段，单次请求的字段重复就返回 400，未进入[准备凭证核验](#prepare-receipt)。网络重试应保持原操作号和原参数。合法的同号重发返回已持久化的决定。
2. 库存恢复任务在 [query](bridge_http.py) 中用 `decode_verdict` 处理原始响应。`object_pairs_hook` 在构造字典前逐个检查解码后的名称，连同值重名和 Unicode 转义后重名都拒绝。若网关或框架已把内容合成字典，丢掉的冲突信息无法在这里还原。
3. 遇到重复字段时 `reconcile` 返回 `WAIT`，到期扫描也跳过待决行。限次退避重查订单主库，持续异常转人工对账。若原操作号一致但预留、会员或数量不符，[apply_verdict](bridge.py) 返回 `CONFLICT`。仅在可信结果与原冻结匹配时，锁定库存行并应用一次。若历史数据已被误放，先核查是否又被售出，本例不自动反转终态。

**复现与验收**　从仓库根目录以普通用户运行。macOS arm64 需 Python 3、pip、curl、tar 和 shasum，可访问 MySQL 官方发行站及 PyPI。[脚本](verify-handoff.sh)调用[隔离环境脚本](../mysql-commission-settlement/mysql-macos-env.sh)，校验发行包并使用临时目录。无需已有服务、Redis 或 Docker。

```sh
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-http
```

[双实例夹具](verify_bridge.py)核验端口、版本和不同的 server UUID。[故障用例](verify_bridge_http.py)从订单库读出真实决定，在计算响应长度之前追加第二个字段，返回完整 HTTP 200。用 `SELECT op,qty FROM booked_order` 查订单库，并在库存库用 `SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state` 逐步断言。进程退出即清掉临时库，直接检查脚本退出码为 0 和下列输出。

```text
duplicate field in POST: 400, no verdict or order; ambiguous GET: WAIT, FENCED 5 / FREE 1, booked 3
expired unresolved and truncated GET remain fenced; original verified decision converges to ORDER 3 / FREE 3 once
```

| 检查点 | 两库实际结果 |
| --- | --- |
| [原客户端](https://github.com/mengxiangsama/middleware-component-lab/blob/36089a4ce170174ebd2328a85d7bea34c483cfe4/labs/mysql-redis-cart-hold/bridge_http.py)加上两次相反决定的回包测试 | 订单表只有 `commit` 3 件。该预留却是 `FREE`，另一个已撤销的预留成为 `ORDER`。 |
| 修复后收到同样两份响应 | 两次均为 `WAIT`。订单仍只有 3 件，3 件加 2 件仍处于 `FENCED`，只有未交接的 1 件正常到期。即使重名的是操作号、预留号、会员、数量字段，或转义后才同名的决定字段，也会拒绝这份回包。 |
| 重发合法请求，再按原号查到唯一的决定，连续恢复两次 | 3 件转订单，撤销的 2 件归还，加到期的 1 件共释放 3 件。第二次不重复变更。 |

2026-12-16（北京时间），macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、两个 MySQL Community 8.0.46 InnoDB 实例及回环 HTTP。另回归无参数、`--multi` 和 `--bridge`。本次覆盖单份预留的状态分账与恢复，未接入真实网关、服务鉴权、支付、自动扫尾、Redis 或跨库多 SKU，未测试再次销售和 Linux 新用例。

参考 [Python JSON 重名处理与解码接口](https://docs.python.org/3.13/library/json.html)、[CPython 3.13.7 解码测试](https://github.com/python/cpython/blob/v3.13.7/Lib/test/test_json/test_decode.py)、[RFC 8259 第 4 节](https://www.rfc-editor.org/rfc/rfc8259.txt)、[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="prepare-receipt"></a>

### 订单已收到建单请求，库存冻结还没提交

**解决什么业务问题？** 库存端在事务里把 1 件商品改成待移交，订单端马上收到请求，随后库存事务回滚。[旧入口](https://github.com/mengxiangsama/middleware-component-lab/blob/b7774ac5946b5033e9d7dc2ac4c86ccae4f5f7a8/labs/mysql-redis-cart-hold/verify_bridge_http.py)直接信任这次请求。用下方未提交用例对照，HTTP 返回 200，订单库已经有 1 条裁决、1 笔订单，原预留却没有交接。

**建议怎么使用？** 同库优先[本地事务](#order-handoff)。分库且允许订单服务读取库存主库时，把已提交的单份待决冻结记录作为准备凭证。首次裁决会多读一次库存主库。库存不可查时推迟处理，可能暂时少卖。若不允许跨库读，改用[库存服务双向 TLS 回查](#inventory-service)。

1. 库存端用 [prepare](bridge.py) 锁预留，核对会员、数量及有效期，提交 `FENCED` 后再投递。操作号和预留号不复用，待决行的会员、数量、操作号不得再变，过期扫描只释放 `CART`。
2. 订单端在 [do_POST](verify_bridge_http.py) 调用 [decide_prepared](bridge.py)。订单连接开启自动提交，先按操作号读原裁决。相同载荷已有终态就原样返回，即使库存已转为 `ORDER` 或 `FREE`。载荷冲突返回 409，核对原请求，不能改参数反复试。
3. 首次建单和撤销都用独立连接以 `READ COMMITTED` 查库存主库。按预留号读到 `FENCED` 且操作号、会员和数量都相符才继续。查无、仍是购物车或查询失败返回 503。用原号查裁决并有限退避，持续异常转人工。503 本身不能证明订单未提交。不要在核验时调用 `prepare`，否则可能把未准备的预留变成待决。
4. 回查和写订单之间没有分布式锁。仅允许依据同一订单库的终态结束冻结。订单事务以操作号唯一键串行化，锁内复核载荷和已有裁决，提交订单与裁决或只写撤销。两次读取之间若已完成交接，按原号重查。回包丢失走[补查与恢复](#cross-db-http-recovery)，不能因倒计时结束自行放货。若系统另有强制解冻路径，先改造该路径再采用此方案。

**复现与核对**　在仓库根以普通用户运行。macOS arm64 准备 Python 3.9+、pip、curl、tar、shasum，可访问 MySQL 官方发行站与 PyPI。[脚本](verify-handoff.sh)复用[校验 MySQL 发行包摘要并安装指定版驱动的脚本](../mysql-commission-settlement/mysql-macos-env.sh)，每次启动两个端口和 UUID 不同的回环实例，退出时清理临时库。无需 Redis 或 Docker。

```sh
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-http
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge
```

两条命令退出码均为 0。前两行来自回环 HTTP，末行来自双库并发测试。

```text
uncommitted / rolled back / absent / SQL failure: 503; mismatched receipt: 409; verdicts 0, orders 0
terminal replay: COMMIT / ABORT unchanged; verdicts 2, orders 1, booked 3
checked COMMIT waited for ABORT on the same operation: ABORT won, no order for 2 units
```

| 业务检查点 | 脚本内的核对方法与结果 |
| --- | --- |
| [过早请求和错单](verify_bridge_http.py) | 写连接已经看见第 3 份预留为待决，另一连接仍读到原记录。分别测试提交前建单、回滚后撤销、缺失预留、临时改名使查询失败，以及预留号、操作号、会员或数量不符。每次订单库 `SELECT (SELECT COUNT(*) FROM verdict), COUNT(*) FROM booked_order` 均为 0、0。库存保留普通 1 件和待决 5 件。 |
| [核验后撤销抢先落库](verify_bridge.py) | 测试事务直接插入 2 件的撤销裁决并暂缓提交。另一连接核验通过后真实等锁。通过事务 ID 找到等待方和阻塞方的连接，确认等待后提交撤销。建单方读回 `ABORT`，该操作号没有订单。 |
| [断线重查、重复恢复再反向请求](verify_bridge_http.py) | 订单库 `SELECT op,qty FROM booked_order` 只有 `commit` 3 件。库存库 `SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state` 得到订单占用 3 件、释放 3 件（撤销 2 件和普通到期 1 件）。 |

2026-12-16（北京时间），macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、两套 MySQL Community 8.0.46/InnoDB。只验证单份冻结记录与裁决绑定。示例假定调用方可信，服务鉴权、生产网关、主从切换、跨库多 SKU、重新售卖与支付未验。历史误建单应先对账，示例不会自动撤销已有订单。

参考 [MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[锁等待](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)、[InnoDB 事务](https://dev.mysql.com/doc/refman/8.0/en/information-schema-innodb-trx-table.html)、[8.0.46 事务用例](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/commit.test)和 [PyMySQL 事务示例](https://pymysql.readthedocs.io/en/latest/user/examples.html)。

<a id="inventory-service"></a>

### 下单不能直读库存库，怎样确认 3 件商品确实已经冻结？

**解决什么业务问题？** 订单与库存分库，库存服务不向订单服务开放数据库。购物车发起结算时，库存事务可能还没提交。另一个使用同一签发机构的报表服务也不应读到会员的预留。成功标准是只有正确的调用方能回查，只有与原冻结一致的请求能首次写裁决，短暂故障后原号重试不会多建单。

**建议怎么使用？** 同库优先[事务移交](#order-handoff)，允许跨库读可[直查库存主库](#prepare-receipt)。库连接需要留在库存侧时，增加一个只读接口。代价是多一次网络调用，还要维护证书和服务授权。接口停机期间，保留冻结会暂时减少可售数量。

#### 接入顺序

1. **库存服务**在 [prepare](bridge.py) 提交后保留不可变的 `FENCED` 记录，通过 [inventory_handler](inventory_https.py) 提供 `GET /prepared/{hold_id}`。HTTPS 服务端要求客户端证书。通过证书链校验后，接口还要求证书的 URI SAN 含 `urn:cart-lab:orders`。只有这时才用独立连接从库存主库按预留号查已提交的待决记录。该身份和测试 CA 只供本例使用。真实接入时应限制签发该身份的权限，业务方还要单独核对会员与预留归属。
2. **订单服务**在业务调用方已经获准建单或撤销后调用 [decide_via_service](inventory_https.py)。传订单主库自动提交连接、原 `Fence`、期望决定、回环端口和客户端 TLS 上下文。客户端校验服务端证书及回环 IP。库存库连接参数只交给库存端。服务端的 `read_fence` 与直读方案复用一份查询。
3. **共用裁决**由 [decide_checked](bridge.py) 先找原操作号。已有终态且载荷匹配，直接返回原决定。首次处理才调用库存接口，严格解码并核对预留号、操作号、会员和数量。全部一致后，在订单事务内用操作号唯一键和行锁再查裁决，防止另一请求已经提交相反决定。争锁过程另见[直读版竞争实测](#prepare-receipt)。
4. **恢复任务**只根据同号同内容的订单终态改变冻结，重放不重复释放。普通到期扫描跳过待决行。回查失败先核实是否已有裁决，限次退避后重试，积压需告警和人工对账。若业务允许绕开裁决强制解冻或复用旧号，不能直接使用本例。

| 看到的结果 | 应怎样处理 |
| --- | --- |
| TLS 握手失败或 HTTP 403 | 暂停提交，核对服务身份、信任链和授权。握手中断时客户端也可能只看到连接关闭。不能把报表服务的拒绝当作预留不存在。 |
| 未查到待决记录、库存查询失败或服务停机 | 返回 `WAIT`，不写新裁决。库存端的 404 不能证明下单已撤销。 |
| HTTP 200 但预留与请求不符 | 返回 `CONFLICT`，核对原请求。不能改数量或换会员重试。 |
| 已有相同载荷的裁决 | 即使库存服务已下线或收到相反请求，也返回原决定。这里的撤销指禁止本次建单，已建订单的取消走关单流程。 |

#### 运行与证据

2026-12-16（北京时间），macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL Community 8.0.46/InnoDB 两实例，命令行 OpenSSL 4.1.0 签发临时证书，Python `ssl` 使用 OpenSSL 3.5.2 完成握手。普通用户准备 Python 3.9+、pip、OpenSSL 3 或更高版本命令行、curl、tar 和 shasum，可访问 MySQL 发行站与 PyPI。在仓库根运行以下命令。

```sh
openssl version
python3 -c 'import ssl; print(ssl.OPENSSL_VERSION)'
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-mtls
```

[启动脚本](verify-handoff.sh)复用 [Mac 隔离环境](../mysql-commission-settlement/mysql-macos-env.sh)，校验 MySQL 发行包并安装指定驱动。[双库夹具](verify_bridge.py)核对版本、端口和实例 UUID。[联调测试](verify_bridge_mtls.py)使用临时 CA、库存、订单和报表服务证书。TLS 上下文加载后即删除临时证书目录。实例与 HTTPS 仅绑定回环随机端口，无需已有数据库或 Docker。

连续三次退出码均为 0，关键输出如下。

```text
no client identity: handshake rejected; report service: 403; inventory reads 0
uncommitted 404 / SQL failure 503: WAIT; mismatched 200: CONFLICT
stopped endpoint: WAIT; fenced 5, verdicts 0, orders 0
restored: verdicts 2, orders 1, ORDER 3 / FREE 2; terminal replay with endpoint down unchanged
```

- 两份原预留为 3 件、2 件。没有客户端证书时未进入 HTTP，报表服务证书受信但接口拒绝，两者均未调用库存读取函数。订单服务在库存事务提交前查不到准备记录，该事务随后回滚。
- 正式准备后，临时改名库存表触发真实 SQL 读取失败，恢复表名再测操作号、会员、数量或预留不符。随后停止 HTTPS 服务，将到期时间设为已过并运行扫描。库存库 `SELECT state,SUM(qty) FROM reserved GROUP BY state` 只有待决 5 件，订单库 `SELECT (SELECT COUNT(*) FROM verdict), COUNT(*) FROM booked_order` 返回 0、0。
- 恢复服务后，更新回环端口，保持原操作号和参数，3 件提交、2 件撤销。再次停服，重复恢复两次并重发相反请求。订单库有 2 个终态，`SELECT op,qty FROM booked_order` 仅有 `book` 3 件。库存为 `ORDER` 3 件、`FREE` 2 件。

**实测边界**　两个 MySQL 进程，订单代码与库存 HTTPS 服务在同一 Python 进程的不同线程，通过真实回环 TLS 通信。仅验证订单向库存回查一份预留的服务身份和接口授权。本步骤反向恢复仍直接查订单库。两个方向都经服务接口时见[订单查单与库存分页补扫](#service-recovery)。本步骤未测数据库访问隔离策略、业务用户授权、证书轮换、生产网关、Redis、跨库多 SKU 或支付。

参考 [Python SSL 上下文与证书](https://docs.python.org/3.13/library/ssl.html)、[HTTPSConnection](https://docs.python.org/3.13/library/http.client.html)、[OpenSSL 证书扩展](https://docs.openssl.org/4.1/man5/x509v3_config/)、[MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

<a id="service-recovery"></a>

### 购物车交接后库存迟迟不退，为什么补扫第二页却为空？

**解决什么业务问题？** 订单和库存服务都不能直读对方的数据库。库存移交结果没能及时落账，补扫遇到三份待决预留。10 号还查不到订单结果，20 号已建单，30 号已有撤销决定。每页两条，处理完 20 号后，待决列表只剩 10、30。此时跳过两条去查第二页，会漏掉本来应该释放的 30 号。

**建议怎么使用？** 单库优先[本地移交](#order-handoff)。仅订单端禁止跨库读时可用[单向回查](#inventory-service)。两边都不能跨库读时，订单服务核实预留，库存恢复任务按原操作号向订单服务查裁决。每页按稳定的预留号往后读，下一遍再从头检查仍待决的记录。多一次服务依赖，换来双方各自管理数据库连接。结果未知期间会暂时少卖。

#### 在哪里接入

1. **订单服务核实冻结。** 继续用 [decide_via_service](inventory_https.py) 通过双向 TLS 查库存服务。首次接受建单或撤销时核对操作号、预留号、会员和数量，订单库按操作号唯一键和行锁裁决。重试先认已持久化的结果。[同号争锁实测](#prepare-receipt)覆盖核验后撤销抢先提交。
2. **订单服务提供只读裁决。** [verdict_handler](order_https.py) 只接受获准的库存服务查询 `GET /verdict/{原操作号的十六进制}`。先验证客户端证书和库存服务身份，再用独立连接按原操作号从订单主库读取。两条 HTTPS 链路在本例中各用一套临时 CA。库存恢复任务只接收库存连接、查单端口和客户端 TLS 上下文。
3. **库存端分页补扫。** 用独立的自动提交连接运行 [recover_page](order_https.py)，仅查 `FENCED`。不在网络等待期间持有库存行锁。[响应校验](bridge_http.py)拒绝不完整或含重名字段的结果。[apply_verdict](bridge.py) 在改账前锁定原预留，复核操作号、会员和数量。提交转 `ORDER`，明确撤销转 `FREE`，相同终态重复应用不再扣还。
4. **继续与重试。** 本例使用正数且不复用的预留号。首批从 0 开始，下一批用最后扫描到的编号，即使该条仍待决。空页只表示这次往后没有更多待决行。下一遍从 0 重查。若处理时间有限，可在批次间保留游标，完成一遍后重置。丢失游标可以从头重扫。生产中要限制每批耗时和重试频率，对长期待决行告警，持续有新行时可按每遍开始时的最大编号限制范围。调度、游标持久化和高水位限制未实测。

```python
from order_https import recover_page

page = recover_page(inventory, port, worker_tls, after=0, limit=2)
if page:
    next_page = recover_page(inventory, port, worker_tls, after=page[-1][0], limit=2)
```

| 回查结果 | 库存端动作 |
| --- | --- |
| 服务返回 403 或客户端报告 TLS 校验错误 | 抛出 `ServiceAccessError`，本次停止，排查授权或信任配置。此前已完成的行保持原结果。 |
| 查无决定、未决、503、连接失败或响应不可用 | 保留冻结，返回 `WAIT`。继续扫描后续预留，退避后重查。倒计时结束不授权释放。 |
| 原号可查，但会员、数量或预留号不符 | 返回 `CONFLICT`，保留冻结并对账。不得改参数强行套用。 |
| 库存已是相反终态 | 抛错并转人工核查，不能倒转已完成的交接。此处撤销是禁止本次建单，已建订单取消另走关单。 |

#### 复现与核对

2026-12-16（北京时间），macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL Community 8.0.46/InnoDB 两实例、OpenSSL CLI 4.1.0、Python ssl 使用 OpenSSL 3.5.2。沿用[单向回查的依赖和临时环境](#inventory-service)。普通用户准备 Python 3.9+、pip、OpenSSL 3+ 命令行、curl、tar、shasum，并能访问 MySQL 发行站和 PyPI。在仓库根运行以下命令。

```sh
sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-recovery
```

[双库入口](verify_bridge.py)核对不同端口和实例 UUID。[服务夹具](verify_bridge_mtls.py)在本机回环地址使用随机端口。[业务断言](verify_bridge_recovery.py)先准备 1、3、2 件，订单侧完成后两笔的裁决，故意暂不回写库存。把到期时间设为已过，普通扫描均不释放。连续三次运行退出码均为 0，关键输出如下。

```text
report 403: no order lookup; SQL 503 and stopped service: WAIT, FENCED 6
mismatch: CONFLICT; page 1: 10 WAIT, 20 ORDER; OFFSET 2 empty, after 20: 30 FREE
first pass: FENCED 1 / ORDER 3 / FREE 2
new pass: 10 FREE; repeat scan empty; replay: verdicts 3, orders 1, ORDER 3 / FREE 3
```

- 受信的报表服务收到 403，订单查询次数为 0。临时改名裁决表触发 503，随后停止订单查询服务。库存端重查三笔均等待，合计 6 件待决。恢复服务后，用错量的旧请求核对真实裁决，结果冲突，库存不变。
- 在库存库用 `SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state` 核对。20 号转订单后，`ORDER BY hold_id LIMIT 2 OFFSET 2` 在待决集合上返回空，`hold_id > 20 ORDER BY hold_id LIMIT 2` 读到 30 号，释放 2 件。换连接再扫，只剩 10 号等待。
- 订单服务明确撤销 10 号后，新一遍释放最后 1 件。再扫为空，重放三条裁决仍为订单占用 3 件、释放 3 件。订单库 `SELECT op,qty FROM booked_order` 只有 `sale` 3 件，`SELECT COUNT(*) FROM verdict` 为 3。

**范围**　两套数据库进程和同一 Python 进程内的两个回环 HTTPS 服务。两条业务查询路径均通过服务接口，测试代码直连两库做布置和断言。未测生产网络与数据库权限隔离、证书轮换、真实进程崩溃、多工作进程并发扫尾、跨库多 SKU 原子交接或释放后再销售。

参考 [MySQL LIMIT 与确定排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[Python TLS](https://docs.python.org/3.13/library/ssl.html) 和 [HTTPS 客户端](https://docs.python.org/3.13/library/http.client.html)。
