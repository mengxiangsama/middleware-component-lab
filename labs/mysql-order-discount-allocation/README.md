# MySQL：把限品券和整单满减分到原订单行

## 解决什么业务问题？

结算算出实付 197 分，但商品行是 51、51、98 分，只知道总额就说不清单退第一行最多退多少。限品券不能分到不适用的商品，除法尾差也不能让各行合计比原单实付多一分。

## 建议怎么使用？

仅当业务允许两种优惠叠加、并且明确约定「先券、再按券后金额分整单优惠」时，采用以下顺序。排序、门槛和券资格由[结算报价](../mysql-coupon-scope/README.md)先判定；本例接收服务端已经认可的优惠总分，不重新判活动。若订单只有总额且不支持逐行退款，可只保存订单合计；以后需要逐行退款时不要拿当前目录反推历史分摊。本例原表的“实付”均指定稿分摊后的应付额。核对独立入账明细请看[用券后逐行对账](#discount-audit)。组合支付需要核对每笔收款的去向时，见[封账批次和并发更正](#payment-snapshot)。

1. 订单准备阶段保留稳定的订单行 ID、各行原分和是否适用限品券。用 MySQL 窗口函数算每行的比例整数部分，剩余分按余数从大到小逐分分配，余数同分按行 ID；第一遍只在可用券的金额中分。不要按相同金额把两行去重。
2. 整单优惠以各行券后余额做比例基数，复用同一算法。0 分基数不分优惠；全部为 0 时允许总优惠为 0，非 0 优惠超过可分余额直接拒绝。全程用整数分；样例限制总额不超过 10 亿分，避免乘法放大溢出。生产额限要结合列类型、币种和实际最大单额。
3. 在创建订单的事务、最终报价复算和已确认回执范围内，保存行原价、两类优惠和实付；至少先核对三类加总。示例锁报价主行，约定其他写路径也遵守同一锁；实际建单时不要把分摊与订单金额拆开提交。
4. 同一已定稿订单只返回原快照，不根据现在 SKU、范围或活动重算；按行退读原实付分，仍需[部分退款总额及预占约束](../../docs/scenarios/partial-refund-budget.md)。多件同一行仍需另定件级分摊和末件尾差；本例不发起退款。

[参数 SQL](allocation.sql)与[事务/夹具](verify_allocation.py)。使用非 root 用户，需 Python 3、pip、curl。Linux x86_64 另需 dpkg-deb、sha256sum，macOS arm64 需 shasum、tar。脚本下载核验 MySQL 8.0.46（Linux 另取 libaio），并将 PyMySQL 1.1.2 装到隔离目录。

若 Go 预览按文本行号分摊，数字 10 会排在 2 前面。用同一批合成报价做对照时运行 `sh labs/mysql-order-discount-allocation/verify.sh --go`，另需 Go 1.24+。[比对程序](verify_go.py)逐行检查两类优惠和应付。见[接入、两种反例及 2026-12-22 实测](../go-decimal-invoice-discount/README.md#numeric-line-ties)。下面的默认命令只跑数据库示例。

2026-12-22 的 macOS arm64 联调使用已校验的本地依赖。若下载慢，可先按[官方包地址和 SHA-256](../mysql-commission-settlement/mysql-macos-env.sh)核验、解包，再把环境变量 `LAB_MYSQL_MAC_ROOT` 指向含 `bin/mysqld` 的解包目录，`LAB_PYMYSQL_DIR` 指向含 PyMySQL 1.1.2 的隔离安装目录。设置这些变量会跳过对应下载，实例和数据目录仍由脚本临时创建。

```sh
sh labs/mysql-order-discount-allocation/verify.sh
```

2026-12-17，OpenAI 托管 Linux x86_64、CPython 3.12.16、真实 MySQL 8.0.46/InnoDB TLS：

| 原行 | 原价（分） | 限品券 | 整单优惠 | 实付 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 51 | 1 | 0 | 50 |
| 2 | 51 | 0 | 1 | 50 |
| 3（不适用券） | 98 | 0 | 1 | 97 |
| 合计 | 200 | 1 | 2 | 197 |

两条金额相同的可用券行按行号拆 1 分尾差；销售规则变化后，原行 1 的分摊仍为实付 50 分。定稿提交前注入失败留下 0 行，重试按原顺序分配；全免、没有适用券基数但券额为正，以及仅整单优惠也测过。只验证 SQL、同库原快照与重演，不验证并发压测、真实券、订单服务、Redis、退款入账或渠道。

参考：[MySQL 窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html)、[整数除法与余数](https://dev.mysql.com/doc/refman/8.0/en/arithmetic-functions.html)、[MySQL 8.0.46 窗口相关源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_sum.cc)。

<a id="discount-audit"></a>

## 整单金额正确，怎样查出一行少记一分、另一行多记一分？

同款按会员和零售分价时，先看[用下单时的价目表核价](#price-book)。建议在[订单核价](../../docs/scenarios/order-price-reconciliation.md#discount-audit)批次分别检查单价与整行入账。这里的 `frozen_line.paid` 是按定稿规则**应付**的商品行净额。要判断实际入账是否相符，必须另取按同一口径记账的 `posted_cents`。用分摊结果复制一份当入账明细，或把整单回款再按同一规则拆一次，都无法发现行间错记。

### 接入对账任务

1. 订单服务在同一事务定稿原行和优惠预算，定稿后禁止修改。对账侧按已封存的订单集合，用 [read_frozen](verify_discount_audit.py) 中的单条 SQL 在同一个 InnoDB 快照中读取已定稿表头与原行。示例限定订单 1、2、3，第 3 单未定稿，不能把它当作零元成交。第 1 单草稿首行已改到 333 分，定稿仍取 51 分。
2. 准备独立封存的订单行和商品入账表。都用字符串 `order_id`、`line_id`，数据库整数 ID 直接转文本。订单还需仓、原始 SKU、带时区的下单时点、优惠前单价 `snapshot_cents` 和正整数数量 `quantity`。入账表每行提供一笔非负整数分，不含运费、退款或其他独立费用。先确认币种、含税规则和优惠范围一致。多笔扣款需先按业务流水去重、确认最终结果并归到原行。只有订单总额时，逐行实收未知。
3. 调用 [audit_discounted](../pandas-effective-price-at-order/discount_audit.py)，传订单行、[含动作和接收时刻的历史报价](../pandas-effective-price-at-order/README.md#withdrawal)、复核截止、定稿分摊和独立入账表。截止只限定报价可见性。核对每批的行清单后按订单号、行号一对一外连接，不能依赖行序、相同 SKU 或等额匹配。单价与数量各限 10 亿以内，单笔订单原价合计不超过 10 亿分。检查单价乘数量等于行原价、再减两类优惠等于行应付、各类优惠合计等于表头。输入需保留整数类型。
4. 同批重跑只返回 DataFrame。报价和入账分别看下表，不能把三个差额相加。缺报价、暂停或过期时相应单价差额留空，仍可独立检查行账。该联调要求有原始单价，若连原始快照也缺失，停止整批核验，单独分析报价时可用[保留未知的原回放](../pandas-effective-price-at-order/README.md#receipt-cut)。

| 输出 | 左项减右项 | 单位 |
| --- | --- | --- |
| `then_delta` | 优惠前单价减下单时可见报价 | 分/件 |
| `audit_delta` | 同一单价减按复核截止所知、下单时已生效的报价 | 分/件 |
| `paid_delta` | 商品行实际入账减定稿应付 | 分/行 |

### 复现与结果

2026-12-20，macOS 26.5 arm64，非 root，CPython 3.13.7、MySQL Community 8.0.46/InnoDB TLS、PyMySQL 1.1.2、pandas 2.2.3、NumPy 2.2.6。仓库根目录运行，需 Python 3.13、pip、curl、tar、shasum 和网络。脚本复用[官方包下载与校验](../mysql-commission-settlement/mysql-macos-env.sh)、[隔离启动器](../mysql-commission-settlement/verify.py)和[固定依赖](../pandas-effective-price-at-order/requirements.txt)。临时数据目录、回环随机端口，不使用已有数据库。默认命令只测分摊，`--audit` 先执行原用例再联调。Linux x86_64 复用上面的准备条件，新增联调本次只在 Mac 运行。

```sh
sh labs/mysql-order-discount-allocation/verify.sh --audit
```

[联调断言](verify_discount_audit.py)中，第 1 单第 4 秒成交。两行同款各 51 分，第 7 秒才收到追溯到第 0 秒的 61 分报价。第 3 行两件各 49 分，减 1 分后整行应付 97 分。第 6 秒三行的两种单价差额都为 0。第 7 秒只有复核价差改变。正常入账 50/50/97，再改成 49/51/97，两次整单都为 197 分。第 8 秒第 3 行收到追溯撤价，复核单价差额为空，正常入账差额仍为 0。

```text
pandas 2.2.3: 2 x 49 -> 97 net; then [0,0,0], review [-10,-10,0], net [0,0,0]
merchandise posted 197 = due 197; line deltas [-1,+1,0]; withdrawn quote unknown
invalid evidence blocked; corrected replay stable; zero and free lines preserved
temporary instance removed
```

另验下单时单价确实相差 1 分、缺报价、跨仓同款、第 2 单全免和真实零价。少行、孤行、重行、空键、浮点金额、超限数量、分摊或表头不平时拒绝出结果。保留原批次，回查缺失凭据并重新封存，乱序重跑得到相同结果。发现实收差异后按原凭证核查，涉及退款先查[可退余额和预占](../../docs/scenarios/partial-refund-budget.md)。

全量行清单及输入版本需由接入方保存。若三份输入同时漏掉一整单或同一无优惠行，连接本身发现不了。并发写入时应先固定各来源的已结算批次，避免混读。真实数据库与 pandas 联调，订单、报价和入账使用合成数据。未验证跨系统一致快照、支付渠道、发起退款、并发发布或大批量性能。

参考 [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[pandas 2.2.3 连接的空键行为和唯一性校验](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge.html)、[可空整数](https://pandas.pydata.org/pandas-docs/version/2.2.3/user_guide/integer_na.html)。

<a id="price-book"></a>

## 同单同款来自两张价目表，行账对得上还需要查报价吗？

**解决什么业务问题？** 同一单两行同款都以 51 分成交，第一行用零售价，第二行用会员价。券后两行各应付 50 分，实收也各为 50 分。即使整单和逐行金额都对得上，第二行的成交单价仍可能偏高。

**建议怎么使用？** 在[上面的对账任务](#discount-audit)保留每行成交时的 `price_book`。调用 [audit_discounted](../pandas-effective-price-at-order/discount_audit.py) 时加 `require_price_book=True`。订单、历史报价和可选作废表的标识约定见[按价目表复核](../pandas-effective-price-at-order/README.md#price-book)。定稿分摊和入账仍按订单号、行号连接。缺列或重复原行时停批补证，避免用另一张价目表代替缺价，也不要重写定稿金额。

复用本页联调依赖，在根目录运行 `sh labs/mysql-order-discount-allocation/verify.sh --audit`。2026-12-21，macOS 26.5 arm64、CPython 3.13.7、MySQL 8.0.46 InnoDB/TLS、PyMySQL 1.1.2、pandas 2.2.3、NumPy 2.2.6。[联调断言](verify_discount_audit.py)复用真实定稿表。两行分别对照零售 51 分、会员 49 分，只有零售后来收到 61 分修订。第 3 行是另一商品。按原行号查看输出。

```text
retail/member: then [0,2,0], review [-10,2,0], net [0,0,0], due 197
```

第 2 行两次都比会员参考单价高 2 分。三行应付为 50、50、97 分，与独立输入的入账明细一致。另验同时遗漏订单与报价的价目表列会被拒绝。订单、价目表与入账明细为合成数据，未验证身份判定或支付渠道。不要由差价直接发起退款。[返回场景](../../docs/scenarios/order-price-reconciliation.md#price-book)

<a id="payment-snapshot"></a>

## 正在核对组合支付时，财务又提交了一版更正怎么办？

**解决什么业务问题？** [逐笔归行](../../docs/scenarios/order-price-reconciliation.md#payment-lines)的两版账合计相同。若导出过程中切换批次，用旧回执和新分录复核会掩盖旧批差异。

**建议怎么使用？** 若定稿行和封账资料均在同一个 InnoDB 实例，使用专用空闲连接、一个短只读事务和明确的批次号。已有可靠的不可变文件时，可直接用 [pandas 离线核对](../pandas-effective-price-at-order/README.md#payment-lines)。

1. [双连接示例](verify_payment_snapshot.py)用单个发布者把封账声明、回执、分配计划、实际分录和当前批次指针放在同一事务。发布 B2 回滚后四张表没有 B2，指针仍在 B1。确认回滚后重试。提交结果未知时先按批次核实内容和指针，不能盲目重发或覆盖旧批。
2. 读取端用 `REPEATABLE READ` 和 `START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY`。读取当前批次一次，后续取数显式绑定该批次。测试中额外重读一次指针，确认另一连接提交 B2 后原读者仍见 B1。读完立即释放快照，再计算报告。
3. [联调入口](verify_discount_audit.py)复用定稿行和订单头。本例只取订单 1，订单原单价及报价历史是固定的内存样本。新事务读 B2 归零，混用 B1 声明和 B2 分录被拒绝。指定 B1 重放，两张结果表与原报告逐项一致。需在源端保留历史，样例未实现防篡改、多发布者仲裁或跨库一致性。

按本页依赖要求，在仓库根用普通用户运行 `sh labs/mysql-order-discount-allocation/verify.sh --audit`。2026-12-22 实测 macOS 26.5 arm64、MySQL 8.0.46 回环 TLS、PyMySQL 1.1.2、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。两次独立临时实例均输出以下结果。使用本轮预备的 `LAB_MYSQL_MAC_ROOT`、`LAB_PYMYSQL_DIR`、`LAB_PANDAS_DIR`，没有连接真实支付渠道。

```text
B1 card=29/21/50 wallet=21/29/47: 197 posted, 0 line errors, 4 assignment errors
InnoDB: rollback kept B1; reader B1 while writer B2; next B2 errors=0; mixed rejected; B1 replayed
temporary instance removed
```

MySQL 官方参考包括 [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)和[事务与一致性快照](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。
