# MySQL：券包到期时不在「可用」和「历史」之间消失

**解决什么问题？** 一张未使用的券到期了，但后台还没更新存储状态。可用页按日期把它排除，历史页只读已经更新的状态，券就两边都不见。把「可用到何时」和「历史由哪些券组成」定义在同一处。

**怎么使用？** 在券包查询服务内用发券记录，不用购物车是否满足门槛来决定券包页签。取一次可信的统一 UTC 截止时间作为参数，按下面顺序计算展示状态，再由状态派生页签、列表和未分页总数。实验约定：状态 0 未使用，1 已用；0 且到期时间为空表示无期限；有限期限为左闭右开，等于截止时间即过期。其他原始状态先进入示例的内部核对口径；生产接入前核对 Java 枚举、历史页产品定义和 NULL 是无期限还是缺数据，按已知业务处理诸如作废、退款退回或冻结，不照搬实验的状态编码。

1. MySQL 用 InnoDB，示例字段是 `account_id, issue_id, issued_at, expires_at, status`，`issued_at/expires_at` 是约定存 UTC 的 `DATETIME(6)`。认证层传入账户，不取客户端声称的账户。可用页取 AVAILABLE，历史页取 USED 和 EXPIRED（页面可用标签区分）。不要等定时任务把过期写回后才让历史页可见。
2. [统一分类 SQL](wallet.sql) 是公共 CTE；列表和 COUNT 在同一条查询中用相同状态条件，只有列表再加游标和 LIMIT。PyMySQL 示例用命名绑定；MyBatis 改为 `#{asOf}` 等实际占位符，用同一个 SQL 片段，不拼接客户端参数。需要同一响应一致时，查列表和计数用一条 SQL 或同一 InnoDB 只读一致性事务；分页按 `issued_at DESC, issue_id DESC`，后页继续用前页时间和唯一 ID，不让并列时间随数据库返回顺序变化。
3. 若有跨页稳定性要求，固定 as_of 只固定时间分类，不能冻结状态修改。只读事务适合短的同请求读取；跨请求固定报表需独立版本或冻结数据集，普通实时券包可在数据变化时刷新。结算另用数据库的当前时间、资格校验及[占券事务](../mysql-coupon-scope/README.md#coupon-expiry-lock)，不要用旧券包的展示结果核销。

<a id="live-pages"></a>
## 券包角标和列表对不上，翻页还会漏新券

**解决什么业务问题？** 可用角标是 3，列表里只能查出 2 张。另一种情况更隐蔽，第一屏刚加载，用户用掉尾页的一张券又收到一张新券，可用总数没变，继续下拉却什么也读不到。

**建议怎么使用？** 只保证一次响应内部一致，用 [read_slice](live_page.py) 即可。还要阻止前后页混用时，才加账户版本和时间检查。两者都在查询服务读取主库，不能拿展示结果抵扣订单。参见[场景与选型](../../docs/scenarios/coupon-wallet-expiry.md#live-pages)。

### 接到查询服务

1. 对照 [verify.py](verify.py) 的 `coupon_issue` 表，主键为账户、发券 ID，索引按账户、发放时间倒序、发券 ID 倒序。用 [wallet.sql](wallet.sql) 分类。在线查询传 `as_of=None`，由数据库取本语句的 `UTC_TIMESTAMP(6)`，固定时间参数只给测试。分页键和值都来自服务端。
2. [live_page.py](live_page.py) 使用新连接、自动提交以及下一事务的 REPEATABLE READ。单条非锁定 SELECT 同时取两个角标、最早的可用券到期时间、版本和当前页。仅分页分支做游标过滤并多取一行判断还有没有下一页。总数 LEFT JOIN 分页结果，越界页仍返回总数，空行不渲染。总数要统计整个账户，不能拿 LIMIT 推断扫描成本。
3. 需要续页检测时，先在隔离库核对表结构和触发器权限，备份、停写，再一次性应用 [revision.sql](revision.sql)。它为存量账户建版本行并加外键。DDL 会隐式提交，部分失败须检查已建对象并恢复或补齐后再开放写入。开户时即使无券也先执行 `INSERT INTO wallet_revision(account_id) VALUES (%s)`，由驱动绑定账户。缺行报错，不能假装空钱包。
4. `cfg` 使用 PyMySQL 连接参数，指定主库 `database` 和默认元组游标。只把 `available` 和 `history` 提供给用户，页长 1 到 100。下面是已有账户的一次服务端调用。首次传 `None`，仅当 `more` 有值时才允许下一页。

```python
from live_page import RefreshRequired, live_page

def load_wallet(cfg, authenticated_account, tab, saved=None):
    try:
        page = live_page(cfg, authenticated_account, tab, previous=saved, limit=20)
        return page, saved is None
    except RefreshRequired:
        return live_page(cfg, authenticated_account, tab, limit=20), True
```

这里的 `saved=None` 只用于明确请求首页。若 HTTP 续页查不到已保存的位置，直接按[续页协议](#http-cursor)返回 409，不能把缺失值传给这个函数。

返回值第二项表示替换列表。对续页失效，清掉两页签缓存，用新首页覆盖两个角标，另一页签重新加载。只把 `items` 和计数等展示数据返回前端。服务端按会话、账户和页签保管 `more`，禁止把客户端传来的对象当作可信状态。错误账户或页签直接拒绝。刷新遇到故障可重试首页，避免无限续页。读操作不做核销或补偿。

- **写入变化**。新增、删除、更新由行级触发器在同一事务递增版本，转移归属同时更新两方。回滚不改变外部可见版本。写操作遇死锁要回滚整个事务，按业务请求号核对后有限重试。保持版本行，不重置或复用版本。禁止绕过触发器的写法，如 TRUNCATE 或外键级联改券。恢复备份或切换数据源后统一废弃旧游标。
- **自然到期**。版本不变也看上次保存的全账户最近到期时刻，包括已翻过的券。当前时间达到该时刻就刷新两个页签。只看新查询的最小值会漏掉刚过期的券。数据库时钟早于上次观察也拒绝续页。接口按语句开始时取时，不能保证返回后仍有效。它不主动推送页面变化。

### 本机复现与核对

仓库根目录运行。准备 Python 3.10+、通过本机 Unix socket 访问的 Docker、已在本机的 `mysql:8.4` 镜像。镜像标签会移动，核对打印的镜像 ID 和 MySQL 版本。[入口](verify_docker.py)通过[共享脚本](../../scripts/lab_mysql_docker.py)创建临时 MySQL，使用内存数据目录、回环随机端口和 TLS，退出时按标签、名称和 ID 清理。无须传入现有库连接。

```sh
(
  set -eu
  deps=$(mktemp -d)
  trap 'rm -rf -- "$deps"' EXIT
  python3 -m pip install --no-cache-dir --no-compile --target "$deps" PyMySQL==1.1.2
  PYTHONPATH="$deps" python3 -B -u labs/mysql-coupon-wallet-expiry/verify_docker.py
)
```

2026-12-19，macOS 26.5 arm64、Docker Desktop 引擎 27.3.1、MySQL 8.4.13/InnoDB（镜像 ID 前缀 `eafc133d1af3`）、Python 3.13.7、PyMySQL 1.1.2，在两个独立实例通过。另用已下载并校验的 wheel 运行上面的 shell 命令，结果一致。接入代码也单独跑过，22 张券先显示 20 张，第二页追加 [2,1]，用掉 #1 又领到 #23 后旧游标触发首页替换，首张变为 #23，总数 22/1。核对退出码 0、以下五行和最后的 `Removed`。断言见 [verify_live.py](verify_live.py)。

```text
PASS split count=3, after use rows=[43,41]; single read totals=2/2, past end=[]
PASS ties [43,42] -> [41], empty=0/0, other account independent, wrong scope refused
PASS rollback kept cursor; swap total=3, unchecked tail=[], refresh=[44,43,42]
PASS changed owner invalidated both wallets, delete invalidated destination
PASS no write, #65 expired: both cursors refresh, totals 2/2 -> 1/3, stored=0
```

先计数，另一连接把 #42 改为已用，旧计数为 3，单次读取显示可用 2、历史 2，另有 1 张内部核对券。再复原 #42，同一事务用掉 #41 并发放 #44，提交前及回滚后仍能读到 #41。提交后直接沿旧游标续查会漏掉 #44，服务要求从首页刷新。最后让 #65 在数据库时间 3 秒后自然到期，期间不写库，版本未变，两个旧游标均失效。新历史第一张是 #65，状态仍存 0，可用仅剩 #64。

同时回归原分类、微秒边界和跨连接快照。下方 Linux 历史记录保留原日期，更新后的 Linux 启动路径未复测。这组查询测试不含 HTTP。游标丢失和响应乱序见[回环测试](#http-cursor)。未测生产迁移、主从延迟、死锁重试及大账户性能。

官方资料见 [MySQL 一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)、[时间函数](https://dev.mysql.com/doc/refman/8.4/en/date-and-time-functions.html)、[触发器语法](https://dev.mysql.com/doc/refman/8.4/en/trigger-syntax.html)、[触发器限制](https://dev.mysql.com/doc/refman/8.4/en/stored-program-restrictions.html)和 [MySQL 8.4.13 触发器测试](https://github.com/mysql/mysql-server/blob/mysql-8.4.13/mysql-test/t/trigger.test)。

<a id="http-cursor"></a>
## 续页位置丢失和网络响应乱序

**解决什么业务问题？** 券包初次返回 `[43,42]`，可用共三张。尾页已从数据库读出 #41，但响应尚未送达。此时 #41 被用掉，账户又收到 #44。新首页变成 `[44,43]`，可用总数仍为三。把旧尾页直接接上去，数量看似正确，却把已用券显示为可用，还漏掉了 #42。

**建议怎么使用？** [实时券包](../../docs/scenarios/coupon-wallet-expiry.md#http-cursor)允许丢弃旧列表时，由服务端判断能否续查，页面判断能否接收本次结果。列表只有一屏时无需保存位置。要求原样回看历史的报表仍需另存快照。

### 接口和页面各做什么

1. 在认证后的查询入口创建并复用 [WalletAPI](wallet_http.py)，传入[上文的主库连接配置](#live-pages)，调用 `api.get(session_id, account_id, path, cursor_header)`，返回 HTTP 状态和待序列化的 JSON 对象。会话标识随登录更换，账户取自服务端。示例将响应标为 `Cache-Control: no-store`，不在日志里记录游标。不要用实验中的身份头代替鉴权。
2. `GET /wallet/available` 或 `GET /wallet/history` 取首页，不带游标。成功返回 `items`、`available`、`history` 和 `cursor`。最后一页的 `cursor` 为 `null`。只有非空时才请求同一路径下的 `/next`，原样带上 `Wallet-Cursor` 头。客户端不能指定数据库版本、排序位置和截止时间。
3. 进程内最多保留 1024 条续页记录，按写入顺序淘汰，读取不消费。游标缺失或未知、会话、账户或页签不匹配、数据变更或跨过到期点时，均返回 `409 {"error":"REFRESH_REQUIRED"}`，不带券和续页位置。这是本接口约定。首页带游标返回 400。数据库连接异常与游标冲突分开处理。
4. 在单个 UI 事件循环维护一个 [WalletView](wallet_http.py)。切换或刷新调用 `first(session, tab)`，续页调用 `more()`。回调保留原请求对象，调用 `receive(request, status, body)`。相同参数的重试也是不同请求。仅当前请求可修改画面且只消费一次。退出登录调用 `clear()`。示例只保留活动页签，若应用另存其他页签，失效时也要清掉。
5. `refresh` 表示已清空，调用方用当前登录上下文重取一次首页。若再次失效，提示用户主动刷新，避免循环。读失败或超时可在当前页面有限重试，未收到成功前不要推进位置。只读展示无需回滚核销。接口不会主动更新静止页面，也不能撤回已经发出的内容。

### 复现和证据

在仓库根目录按[本机复现与核对](#live-pages)准备本地 Docker、已有的 `mysql:8.4` 和 Python 3.10+。上面的临时依赖安装命令可直接复用。若当前虚拟环境已有 PyMySQL 1.1.2，直接执行以下命令。

```sh
python3 -B labs/mysql-coupon-wallet-expiry/verify_docker.py
```

[入口](verify_docker.py)先回归原查询，再运行 [HTTP 用例](verify_http.py)。本节用两个合成账户，在回环随机端口发真实 GET 请求，查询本轮隔离的 InnoDB。用事件在 SQL 连接关闭后、HTTP 发送前暂停指定响应，无需猜测网络延迟。2026-12-19 在 macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13（镜像 ID 前缀 `eafc133d1af3`）用两个全新实例复测通过。核对上文五项回归、以下三行、`Removed` 和退出码 0。

```text
PASS HTTP missing/unknown/wrong scope -> 409; store loss -> clear + first; late 409 ignored
PASS HTTP swap -> 409; late 200 [41] ignored; same cursor twice -> [44,43,42] once
PASS HTTP switch ignored old first; no write at expiry -> history 409 -> [85,83], 1/4
```

| 刻意安排的顺序 | 实际核对 |
| --- | --- |
| 只替换进程内游标表，保留客户端和数据库。两次旧续页都收到 409 | 当前错误清空后重取 `[43,42]`，另一次 409 晚到，首页、3/1 计数和新游标不变。缺头、空头、未知句柄、跨账户、同账户另一次登录和跨页签均无法续读。 |
| #41 被用掉并在同一事务发 #44，旧尾页晚到 | 旧位置续读返回 409。若直接追加旧结果会得到 `[44,43,41]`。实测新首页和 3/2 计数保持不变，续读只补 #42。同参数旧回调先到、后到及重复交付均未多加一张。 |
| 切到账户 B 历史页后账户 A 首页才返回。随后 #85 自然到期 | 历史页保持 `[83,82]`。从设定到期时间后到续读之间版本不变，续页仍返回 409。刷新后首张为 `[85,"EXPIRED"]`，可用/历史从 2/3 变成 1/4。 |

HTTP 使用标准库测试服务器和合成登录映射。未验证生产认证、移动客户端、网络断连、数据库故障、多节点共享、进程重启或高频变更下的刷新次数。替换游标表只验证状态丢失。后续[连续失效与手动恢复](#bounded-refresh)单独记录。不要将测试服务器对外开放。

参考 [Python HTTP 服务](https://docs.python.org/3.13/library/http.server.html)、[HTTP 客户端](https://docs.python.org/3.13/library/http.client.html)、[CPython 3.13.7 HTTP 测试](https://github.com/python/cpython/blob/v3.13.7/Lib/test/test_httpservers.py)和 [RFC 9110 的 409 语义](https://www.rfc-editor.org/rfc/rfc9110#section-15.5.10)。

<a id="bounded-refresh"></a>
## 券包翻页总跳回第一屏，怎样限制自动刷新

**解决什么业务问题？** 用户一边用券一边领券，每次可用总数都是五张。第二页的游标失效，程序自动重读首页。首页成功后若把自动重试次数归零，再翻页又会回到开头。即使中间成功追加了一页，也可能一直读不到尾页。

**建议怎么使用？** 在[允许重新开始的实时券包](../../docs/scenarios/coupon-wallet-expiry.md#bounded-refresh)里，把一次自动重读机会留给偶发冲突。同一次浏览再次失效时清掉不完整结果，提示用户稍后手动刷新。若产品不接受自动跳回，直接用 [WalletView](wallet_http.py) 在首次 `refresh` 后等用户操作。一屏能放下全部券时用[单条查询](#live-pages)即可。

### 接到现有列表页

沿用[回环示例的接口](#http-cursor)和[版本表](revision.sql)。发券和用券都要在各自的事务里更新账户版本。[查询层](live_page.py)在同一条 SQL 读版本、列表、计数和到期信息。新请求发现不能续读时，API 返回 `409 REFRESH_REQUIRED`。成功返回的首页只说明该次读取成功。

在页面的串行事件循环中保留一个 [BoundedWalletView](wallet_http.py) 实例，退出登录时调用 `clear()`。请求回调带回创建时的原对象。以下动作由[可执行用例里的 exercise_churn](verify_http.py)演示。

| 页面事件 | 接入动作 |
| --- | --- |
| 用户打开、主动刷新或切换页签 | 用当前登录上下文发送 `view.first(session, tab)` 返回的请求。此时才重新允许一次自动重读。继续下拉仅在有游标时调用 `view.more()`。 |
| 回调调用 `view.receive(request, status, body)`，返回 `applied` 或 `ignored` | 前者展示新数据，后者不更新画面也不发请求。相同参数的旧请求、重复回调和切换前的回包都要先做这一步。 |
| 返回 `reloading` | 旧明细、角标和游标已经清空。在本次回调中只派发一次准备好的 `view.pending`。不要再调用 `first()`，也不要在成功时重建页面对象。 |
| 返回 `paused` | 停止自动加载，显示 `view.notice` 的“券包发生变化，请稍后手动刷新”。无待发请求，直接调 `more()` 会被拒绝。用户主动刷新才重新取首页。 |
| 其他错误 | `503` 的 `retry` 表示读失败，可交给用户重试。不要把它或任意其他 409 接到自动重读分支。超时重试若启用，需另设总耗时和次数上限。 |

这是只读恢复，不应补发优惠券或撤销已用记录。自动重读限制只在当前页面实例内生效，无法控制用户连续手动刷新、多设备或代理重发。要求写入不停时也能翻完打开时那份清单，需要额外保存快照，本例未实现。

### 从仓库根目录复现

按[本机复现与核对](#live-pages)准备 Python 3.10+、PyMySQL 1.1.2、本机 Docker 和已有 `mysql:8.4`。已具备依赖时运行下列命令，无须连接业务库。Linux 的 `verify.sh` 不包含 HTTP 断言。

```sh
python3 -B labs/mysql-coupon-wallet-expiry/verify_docker.py
```

2026-12-20，macOS 26.5 arm64、Docker Desktop 引擎 27.3.1、MySQL 8.4.13/InnoDB（镜像 ID 前缀 `eafc133d1af3`）、CPython 3.13.7、PyMySQL 1.1.2。在两个全新实例上执行最终代码，原查询与 HTTP 用例均通过。核对以下三行、对应容器的 `Removed` 和退出码 0。

```text
PASS busy wallet 200/409/200/200/409 -> one auto first, paused; late 200 [52] ignored
PASS manual refresh -> [57,56,55,54,53], 5/2; matches MySQL
PASS new visit can restart; tab switch ignores late auto first, history=[53,52,51]
```

1. 账户 230 每页两张，首页 `[55,54]`，可用/历史为 5/0。另一连接把 #51 标为已用并发放 #56，续页失效。自动首页变为 `[56,55]` 和 5/1，继续读到 `[54,53]`。重复交付第一次 409 没有再次派发。
2. 暂扣已查出 #52 的尾页响应。用掉 #52 并发放 #57，重试原位置再次收到 409。两次换券各让版本增加 2。上面的五个状态对应当前请求，另有一条迟到的 200。它没有恢复 #52，也没有清掉暂停提示。在临时副本中让自动刷新也调用公开的 `self.first(...)`，第二次冲突又返回 `reloading`，暂停断言如期失败。
3. 停止写入后手动刷新，提示清除。三页拼接与独立查询 `SELECT issue_id FROM coupon_issue WHERE account_id=230 AND status=0 ORDER BY issued_at DESC, issue_id DESC` 逐项相同。该夹具没有到期日，实际分类仍须检查到期时间。另一次打开后用 #53 换 #58，在自动首页返回前切到历史，迟到首页未覆盖历史三张。

运行的是单进程 Python 页面状态与回环 HTTP、真实 MySQL 事务。写入按指定顺序交错，没有做持续压测。未验证移动端渲染、生产登录、实际核销或跨节点状态共享。

参考 [MySQL 8.4 一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)、[触发器示例](https://dev.mysql.com/doc/refman/8.4/en/trigger-syntax.html)、[8.4.13 版本文件](https://github.com/mysql/mysql-server/blob/mysql-8.4.13/MYSQL_VERSION)和 [Python HTTP 客户端示例](https://docs.python.org/3.13/library/http.client.html#examples)。

## Linux 入口与原分类验证

Linux x86_64 非 root，Python 3、curl 和 dpkg-deb，在仓库根目录运行：

```sh
sh labs/mysql-coupon-wallet-expiry/verify.sh
```

脚本下载并校验 MySQL 8.0.46 和 libaio，安装 PyMySQL 1.1.2 到临时目录，初始化隔离实例。运行后移除该实例和本轮下载，不需要 Docker。生产不用 Python，驱动仅供实测。

2026-12-15，在 OpenAI 云端 Debian 13.7 Linux x86_64、Python 3.12.16、MySQL 8.0.46/InnoDB 验证：

| 合成券 | 到期前一微秒 | 恰好到期 | 到期后一微秒 |
| --- | --- | --- | --- |
| #11 未用、旧查询 | 可用 | 两页都无 | 两页都无 |
| #11 未用、按统一规则 | 可用 | 历史：已过期 | 历史：已过期 |
| #12 未用、无期限（未更新之前） | 可用 | 可用 | 可用 |
| #13 已使用 | 历史：已用 | 历史：已用 | 历史：已用 |

#11 的存储状态仍是 0。旧查询的未知状态 2＋有到期日在相等时仍没进历史；状态 2＋NULL 在旧查询一直进历史，两者在新夹具里先归内部核对。各组列表和总数无重漏，不会混入另一账户。创建时间并列时，固定时点的可用页按 ID 读 `[16, 12] → [11]`。同一 as_of，另一连接把 #12 改为已用后，旧事务仍查到 `[16,12]`，新事务只查到 `[16]`。用过期前的展示时点能看到 #11，但按数据库实时 UTC 的独立资格检查已拒绝，未执行核销。

另有「靠后台更新成过期状态再分组」的做法，持久状态适合审计或索引；更新延迟时不能单独承担实时展示。未测生产券状态、定时器、MyBatis、实际核销、HTTP 分页持久快照或大型券包查询计划。

官方资料：[MySQL CASE](https://dev.mysql.com/doc/refman/8.0/en/flow-control-functions.html#operator_case) · [当前时间与时区](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

<a id="client-stop"></a>

## 券包清空导致重复加载，切页时如何停掉旧请求？

[券包场景](../../docs/scenarios/coupon-wallet-expiry.md#client-stop)中，若列表缩短会立即触发加载，先让加载入口判断状态，再考虑节流。节流只能推迟下一次触发。

- 每个活动页面创建一个 [walletClient](wallet_client.mjs)，传入受信任的 API 源。打开或用户主动刷新调用 open('available')，切历史用 open('history')，卸载或退出登录用 close()。视图只读 state.value。按现有 [WalletAPI](wallet_http.py) 的路径和 Wallet-Cursor 请求头接入，实际会话由项目 HTTP 层提供。
- 触底、空列表事件只调用 more()。shallowRef 一次替换整页，loading、paused、error 和 closed 都不能续页。首次续页 409 REFRESH_REQUIRED 自动重读一次，第二次暂停并提示手动刷新。示例遇 503 清屏等用户重试，区别于上节保留旧页的处理。只读操作无需反向用券。
- 切换时 AbortController 取消旧请求，读取正文后和异常路径都检查请求身份。服务端可能已开始查询，不能据此认定 SQL 也停止了。

从仓库根运行。需要 Node.js 22.16.0、npm 和 npm 仓库访问，依赖装在临时目录。仅运行客户端实验，无需数据库。

~~~sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  cp labs/mysql-coupon-wallet-expiry/wallet_client.mjs labs/mysql-coupon-wallet-expiry/verify_client.mjs "$tmp/"
  cd "$tmp"
  npm install --no-audit --no-fund --ignore-scripts --no-package-lock --no-save @vue/reactivity@3.5.22
  node verify_client.mjs
)
~~~

[验证脚本](verify_client.mjs)在回环随机端口返回预设响应，实际运行 Vue 同步 watch 和 Node fetch。四次请求依次为首页、失效续页、自动首页、再次失效。两次清空引发的同步回调和在途重复触底都被挡住。手动恢复后读两页，再让服务端扣住新续页，切历史时确认旧响应未写完就关闭。最后检查 503 不触发自动重读。

2026-12-27，macOS 26.5 arm64、Node.js 22.16.0、npm 10.9.2、@vue/reactivity 3.5.22，两次输出的前两行如下。后续新增的编号检查见[跨页编号](#issue-id)。

    paused requests=4 reload=1 blockedOnClear=2
    manual=53,52 oldHTTP=cancelled history=40 unavailable=error requests=10

未渲染浏览器或移动端组件，未验证认证、弱网或数据库取消。MySQL 历史实测见[连续换券](#bounded-refresh)，与本次客户端结果分开。

[Vue 监听实现](https://raw.githubusercontent.com/vuejs/core/v3.5.22/packages/reactivity/src/watch.ts) · [Vue 测试](https://raw.githubusercontent.com/vuejs/core/v3.5.22/packages/reactivity/__tests__/watch.spec.ts) · [Node 全局接口](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/globals.md) · [Vue 官方示例](https://raw.githubusercontent.com/vuejs/docs/main/src/guide/essentials/watchers.md)

<a id="issue-id"></a>

## 两页发券编号合并后重复，如何查到精度损失？

[券包场景](../../docs/scenarios/coupon-wallet-expiry.md#issue-id)的发券记录使用 BIGINT。若 [HTTP 适配器](verify_http.py)按数字返回编号，默认 JSON 解析可能让不同记录产生同一个列表键。优先约定字符串编号。兼容旧接口时，须拿到未被中间层重新序列化的原文。

[wallet_client.mjs](wallet_client.mjs) 在 fetch 后用 response.text() 和 JSON.parse 的 reviver 读取 context.source。按当前二维数组协议，每行第一列为编号，保留为文本，其他列和角标保持原类型。仅接受 1 到 9223372036854775807 的规范十进制表示。若运行时没有数字原文能力，要求服务端发字符串。调用方需同步修改小编号的比较和缓存键，禁止再转 Number。

按[上节](#client-stop)安装同一份临时依赖，运行 node verify_client.mjs。[用例](verify_client.mjs)直接构造两页原始数字，避免测试数据在发送前就被舍入。2026-12-27，macOS 26.5 arm64、Node.js 22.16.0、@vue/reactivity 3.5.22，先用旧客户端复现，再运行修正版本两次。

    原始两页    9007199254740993, 9007199254740992
    旧客户端    9007199254740992, 9007199254740992
    修正后      "9007199254740993", "9007199254740992"
    numericKeys=1 exactKeys=2 maxText=ok invalid=3 requests=16

前十次请求回归暂停、恢复、切页取消及 503。新增六次覆盖两页、字符串上限、越界数字、会被舍入为整数的小数和带前导零的字符串。后三者均进入 error，列表为空，不自动重试。仅客户端和回环 HTTP 实测，服务端返回预设数据。

[V8 解析实现](https://raw.githubusercontent.com/nodejs/node/v22.16.0/deps/v8/src/json/json-parser.cc) · [Node fetch](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/globals.md) · [ECMAScript 规范](https://raw.githubusercontent.com/tc39/ecma262/main/spec.html) · [TC39 原文示例](https://raw.githubusercontent.com/tc39/proposal-json-parse-with-source/master/README.md)

<a id="login-switch"></a>
## 券包复用页面时，如何让旧登录的回调失效？

[换号场景](../../docs/scenarios/coupon-wallet-expiry.md#login-switch)中，取消正在加载的旧尾页还不够。旧页面卸载和定时刷新可能在新账号登录后才执行。若始终只有一次登录，直接用 walletClient 即可。复用视图时用 [walletSessions](wallet_client.mjs) 为每次登录创建独立对象。

~~~js
const sessions = walletSessions(origin) // 视图只读 sessions.state.value
function onSignedIn() {
  const login = sessions.begin()
  return {
    refresh: () => login.open('available'),
    loadMore: () => login.more(),
    signOut: () => login.end()
  }
}
~~~

1. 身份切换开始时同步调用旧对象的 signOut。新会话就绪后再调用 onSignedIn 并执行返回对象的 refresh。回调捕获当次 login，不要在旧回调中查找最新对象。即使同一账号重登也创建新对象。
2. begin 先替换响应式视图的数据来源，再关闭旧请求。旧对象返回 obsolete 时忽略结果。退出后列表为空，计数和游标均为空值。新请求失败保持新会话，手动重读，不恢复旧券。已发送的 SQL 是否停止仍取决于服务端。
3. 认证上下文、清除持久化缓存、校验游标归属由应用负责。这个控制器只处理页面状态，不能据此认定服务端已阻止跨账号查询。

从仓库根运行[回环验证](verify_session.mjs)，需要 Node.js 22.16.0 和 npm。

~~~sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  cp labs/mysql-coupon-wallet-expiry/{wallet_client,verify_session,verify_client}.mjs "$tmp/"
  cd "$tmp"
  npm install --no-audit --no-fund --ignore-scripts --no-package-lock --no-save @vue/reactivity@3.5.22
  node verify_session.mjs
  node verify_client.mjs
)
~~~

2026-12-29，macOS 26.5 arm64、Node.js 22.16.0、npm 10.9.2、@vue/reactivity 3.5.22。两次运行均实际监听回环随机端口，挂起旧续页，新登录后核对连接关闭、各请求的游标头和响应式列表。服务端按顺序返回预设券号。

~~~text
switch cleared=true oldHTTP=cancelled stale_callbacks=ignored new=201,202 requests=4
logout cleared=true relogin=301 old_end=ignored requests=5
~~~

原有连续失效暂停、切页取消与大编号解析回归通过。未接真实登录服务、MySQL 或手机界面。

[Vue computed 示例](https://vuejs.org/api/reactivity-core.html) · [3.5.22 计算属性测试](https://raw.githubusercontent.com/vuejs/core/v3.5.22/packages/reactivity/__tests__/computed.spec.ts) · [Node HTTP 示例](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/http.md)
