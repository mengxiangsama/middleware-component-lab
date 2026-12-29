# 券包到期后，优惠券不应从两边消失

**解决什么业务问题？** 用户刚见到一张可用券，到期后可用列表里没了，历史也找不到。两页若分别靠到期时间和后台写回状态判断，会留下这个空档。

**建议怎么使用？** 如果产品规定「过期未用券也进入历史」，在券包查询层从同一截止时间计算展示状态：已用归已用，未用且到期时间小于等于查询时点归过期，其余有效的未用券归可用。列表与总数一起复用这个口径。明确无到期时间、作废与未知状态的规则；不要把不识别的状态判成可用。用发券记录作单位，和购物车合资格金额不是同一个问题。

| 方案 | 选择条件 |
| --- | --- |
| MySQL 即时分类 | 推荐处理存储状态延迟。真实 MySQL 已验证到期前、等于和之后，状态 0 未更新仍立即进历史，已使用仍是已用。 |
| 以已落库状态展示 | 管理端只看审核、归档或异步处理进展时可以用。若对用户承诺实时过期，写回未完成不得让券从两页都消失。 |
| 结算时重新校验 | 券包仅展示；[限品结算及锁后判有效期](coupon-scoped-threshold.md)才负责使用资格，不信任展示时点。 |

在券包 API 读取认证账户 → 统一分类 → 从同一状态集合分页、计数并渲染。排序用创建时间加唯一发券 ID，固定展示时间不等于冻结数据库变化。[MySQL 运行与证据](../../labs/mysql-coupon-wallet-expiry/README.md) · [公共分类 SQL](../../labs/mysql-coupon-wallet-expiry/wallet.sql)。验证使用合成状态规则，未定位线上故障。

<a id="live-pages"></a>
## 角标显示三张可用，只列两张，或者继续下拉漏了新券

先看问题发生在哪一次请求。一次返回内，先数再查时另一连接可能刚用掉一张券。即便两次使用相同截止时间，也可能读到不同提交。跨请求时，用户用掉一张又收到一张，总数不变，按旧位置继续读仍会漏掉排在前面的新券。

| 展示承诺 | 选择和代价 |
| --- | --- |
| 本次列表和两个角标一致 | 用 [单条分类查询](../../labs/mysql-coupon-wallet-expiry/wallet.sql)和 [read_slice](../../labs/mysql-coupon-wallet-expiry/live_page.py) 一次返回。无需版本表，空页也保留总数。若需分开查，可在同一短事务里复用一致性读和查询时点。 |
| 连续翻页遇变化就刷新 | 允许放弃旧列表时，增加[账户版本和触发器](../../labs/mysql-coupon-wallet-expiry/revision.sql)。每次续页同时检查版本与上次读取的最近到期时间。多一次版本维护，热门账户写入会竞争，持续变更时可[限制自动重读](#bounded-refresh)。 |
| 要求多次请求始终看到同一份历史结果 | 另做冻结明细或可重建版本的快照。当前版本号只能识别变化，不能读回旧内容，未验证此方案。 |

在券包查询服务调用 `live_page`。从认证上下文取账户，服务端保存续页状态。遇 `RefreshRequired` 丢弃两页签旧内容和计数，重新取首页，禁止把新结果接到旧列表尾部。只要有一张可用券到期，即使没有数据库写入，也要刷新历史页。下单另查[限品金额与锁后有效期](coupon-scoped-threshold.md)。

[本地命令和逐项结果](../../labs/mysql-coupon-wallet-expiry/README.md#live-pages) · [隔离实例入口](../../labs/mysql-coupon-wallet-expiry/verify_docker.py) · [双连接断言](../../labs/mysql-coupon-wallet-expiry/verify_live.py)。2026-12-19 在 macOS arm64、MySQL 8.4.13 实测，换券后可用仍为 3，刷新得到 `[44,43,42]`。无写入到期后可用和历史从 2/2 变为 1/3。这组断言只覆盖查询层和数据库写入。HTTP 续页见下节，未验证移动端、提醒送达或实际核销。

<a id="http-cursor"></a>
## 券包续页游标丢了，或旧响应把刚刷新的首页改回去了

**解决什么业务问题？** 服务端丢了翻页位置，第二页收到的却是第一页。另一个常见现象是下拉刷新后，已用的券又被追加到可用列表。后一条请求可能读到了正确的新数据，前一条查询的结果却更晚送达。

**建议怎么使用？** 只查一次列表和角标，用[一次查询](#live-pages)。跨请求翻页且允许重新开始时，在券包 API 给首页和续页分开入口。续页无有效游标或数据库视图已经变化，明确让页面刷新。页面按请求实例接收结果，**先判断请求是否仍有效，再处理成功或错误**。只在服务端查版本，挡不住已经离开数据库的旧结果。

- 查询服务从认证上下文取会话和账户。[WalletAPI](../../labs/mysql-coupon-wallet-expiry/wallet_http.py) 用不透明句柄查回续页位置，交给 [MySQL 查询层](../../labs/mysql-coupon-wallet-expiry/live_page.py)检查版本与到期时间。进程丢失状态后需要重读首页。多实例若频繁切换节点，先评估能否接受这种刷新成本。
- 页面在刷新、切换账户或页签时撤销旧请求的显示资格。当前续页收到 `409 REFRESH_REQUIRED` 才清旧列表、两个计数和游标，重新取首页。晚到的成功不能追加，晚到的失效也不能清屏。重试同一游标只接收最后一次请求的结果。下单资格仍需[重新校验](coupon-scoped-threshold.md)。
- [复现命令与实测记录](../../labs/mysql-coupon-wallet-expiry/README.md#http-cursor) · [HTTP 时序断言](../../labs/mysql-coupon-wallet-expiry/verify_http.py) · [启动入口](../../labs/mysql-coupon-wallet-expiry/verify_docker.py)。2026-12-19 在本机回环 HTTP 和 MySQL 8.4.13 实测，旧尾页 `[41]` 未混入新列表，最终为 `[44,43,42]`。单进程、单活动页签，未测真实移动端、身份认证或多节点游标共享。

<a id="bounded-refresh"></a>
## 领券和用券接连发生，券包一翻页就自动跳回首页

**解决什么业务问题？** 续页发现列表变化就重读首页，写入频繁时，用户看到的可用总数没变，却一直翻不到底。

**建议怎么使用？** 如果接受重新浏览最新券包，限制为每次打开、切换或手动刷新后最多自动回首页一次。只看一屏用[一次查询](#live-pages)。不接受自动跳回时用[普通页面](#http-cursor)在首次失效后等用户刷新。如果必须读完打开时的原清单，需另存快照，库内没有这个验证。

- MySQL [账户版本与到期检查](../../labs/mysql-coupon-wallet-expiry/live_page.py)决定能否续查。页面保留 [BoundedWalletView](../../labs/mysql-coupon-wallet-expiry/wallet_http.py)，只有当前请求的 `409 REFRESH_REQUIRED` 才走刷新流程。首次 `reloading` 只发送已生成的 `pending`。首页和后续页成功都不重置次数。再次失效返回 `paused`，清空列表、角标与游标，提示稍后手动刷新。迟到响应不能改回旧列表。
- [运行入口](../../labs/mysql-coupon-wallet-expiry/verify_docker.py) · [两次换券、暂停和恢复断言](../../labs/mysql-coupon-wallet-expiry/verify_http.py) · [接入步骤和证据](../../labs/mysql-coupon-wallet-expiry/README.md#bounded-refresh)。2026-12-20 在 macOS arm64、Python 3.13.7 回环 HTTP 和 MySQL 8.4.13 验证。自动重读一次后再次失效，迟到的 #52 没有显示。写入停止后手动刷新，三页得到 `[57,56,55,54,53]`，可用/历史为 5/2。仅覆盖页面状态和真实查询，未测真实手机界面或多端限流。只读刷新无需反向核销，活动余量看[领券配额](coupon-claim-quota.md)，下单用券看[结算资格](coupon-scoped-threshold.md)。

<a id="client-stop"></a>

## 券包清空后又触发加载，切到历史还在查可用券

**怎么处理？** 若用响应式列表，把触底和空列表回调都接到 [more](../../labs/mysql-coupon-wallet-expiry/wallet_client.mjs)。它只在列表就绪且有游标时续页。把列表、计数、游标和阶段一起替换，让同步监听器也看得到暂停状态。首页只由打开页面、用户切换页签或手动刷新触发，另允许[一次自动重读](#bounded-refresh)。

不同登录共用页面时先看[换号隔离](#login-switch)。切页先让旧请求失去修改页面的资格，再中止网络请求。这样既能减少无用传输，也不会把旧请求取消当成新页失败。只显示一屏时无需续页逻辑。要求保留原始清单时，取消和刷新都不能替代服务端快照。

[回环用例](../../labs/mysql-coupon-wallet-expiry/verify_client.mjs) · [命令与结果](../../labs/mysql-coupon-wallet-expiry/README.md#client-stop)。2026-12-27，Node.js 22.16.0 和 @vue/reactivity 3.5.22，实测两次清空均未多发请求，手动恢复显示 53、52，切页后旧连接关闭，历史只显示 40。服务端按脚本返回数据，本次未联调 MySQL 或手机界面。

<a id="issue-id"></a>

## 券包两张券的编号只差一位，翻页后为什么变成同一个？

**建议先比对响应原文。** 如果两页的 issue_id 原文不同，JavaScript 解析后却相同，先修编号传输，再考虑去重。推荐服务端在 JSON 序列化前输出十进制字符串，列表键、选中值和后续接口始终保留文本。若原文就错了，回查查询结果和网关转换，客户端无法补回丢失的位数。

既有接口必须发数字时，[客户端](../../labs/mysql-coupon-wallet-expiry/wallet_client.mjs)从响应文本解析，读取原始数字片段，不对舍入后的 Number 做字符串转换。示例限定正的有符号 BIGINT。编号非法或运行时无法保留数字原文时清空并报错，不用猜测值发起核销。修复后清掉旧选择，重读首页。处理同一张券的重复请求仍需服务端幂等校验。

[跨页验证](../../labs/mysql-coupon-wallet-expiry/verify_client.mjs) · [命令及前后结果](../../labs/mysql-coupon-wallet-expiry/README.md#issue-id)。2026-12-27，Node.js 22.16.0、@vue/reactivity 3.5.22，回环 HTTP 预设两页，旧版读出相同编号，修正后保留两张。未测实际网关、MySQL 联调、页面渲染或核销。

<a id="login-switch"></a>
## 切换账号后旧券又出现，或者旧页面卸载清掉新账号的券怎么办？

同一登录内切页用[请求取消](#client-stop)。如果多个登录复用一个视图，改用 [walletSessions](../../labs/mysql-coupon-wallet-expiry/wallet_client.mjs)。每次登录生成独立操作对象，列表绑定统一的 state。旧对象的刷新、触底、退出都失效，避免延迟回调再发请求或清空新列表。

券包退出登录清空列表、两个计数与游标，重新登录从首页开始。认证层须先结束旧登录的视图操作，等新身份确认再加载。服务端仍须验证每次访问的账号及游标归属。

[运行方法和证据](../../labs/mysql-coupon-wallet-expiry/README.md#login-switch) · [测试脚本](../../labs/mysql-coupon-wallet-expiry/verify_session.mjs)。2026-12-29，Node.js 22.16.0、Vue 响应式库 3.5.22，两轮本机 HTTP 验证新列表仅有 201、202，旧回调不能清掉重登后的 301。响应由测试服务预设，未验实际认证、移动端或数据库联调。
