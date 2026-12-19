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

同时回归原分类、微秒边界和跨连接快照。下方 Linux 历史记录保留原日期，更新后的 Linux 启动路径未复测。未测生产迁移、HTTP 游标存储、客户端响应乱序、主从延迟、死锁重试及大账户性能。

官方资料见 [MySQL 一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)、[时间函数](https://dev.mysql.com/doc/refman/8.4/en/date-and-time-functions.html)、[触发器语法](https://dev.mysql.com/doc/refman/8.4/en/trigger-syntax.html)、[触发器限制](https://dev.mysql.com/doc/refman/8.4/en/stored-program-restrictions.html)和 [MySQL 8.4.13 触发器测试](https://github.com/mysql/mysql-server/blob/mysql-8.4.13/mysql-test/t/trigger.test)。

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
