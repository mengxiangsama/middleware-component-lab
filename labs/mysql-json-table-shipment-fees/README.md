# MySQL JSON_TABLE 拆分发货费用账单

物流回调可能用一份 JSON 携带同一发货单的运费、保险费和折扣。对账程序可以把回调保存到 MySQL 的 JSON 字段，用 `JSON_TABLE` 展开费用数组，按发货单核对明细与金额。数组序号可以用于定位供应商原始回调中的费用项。

| 组件 | 在项目里的用法 |
| --- | --- |
| 物流回调接收服务 | 保存包含 `shipmentId` 和 `fees` 数组的原始 JSON，供后台对账和回查。 |
| MySQL `JSON_TABLE` | 用 `NESTED PATH` 展开费用数组，将金额转成 `DECIMAL`，同时保留费用位置和字段存在标记。 |
| 对账查询 | 用发货单号聚合完整明细，将存在待确认金额的单据总额置为 SQL `NULL`，供人工复核。 |

## 接入步骤

1. 将回调 JSON 存入 `shipment_webhooks.payload`。在 [fees.sql](fees.sql) 中，`JSON_TABLE` 从根对象提取 `shipmentId`，并按 `$.fees[*]` 每项生成一行。
2. 用 `FOR ORDINALITY` 得到从 1 开始的费用序号，查询时按事件及序号排序。用 `DECIMAL(12, 2)` 读取金额，保留两位小数。
3. 为金额设置 `NULL ON EMPTY ERROR ON ERROR`。金额字段缺失时返回 SQL `NULL`，`EXISTS PATH` 为 0。字段明确填了 JSON `null` 时也返回 SQL `NULL`，字段存在标记为 1。金额被写成对象时，严格转换报错。
4. 用 `COUNT(fee_amount) = COUNT(*)` 检查本单费用金额是否齐全，再计算 `SUM(fee_amount)`。保留缺失字段数和待确认金额数，供对账处理。

## 运行与验证

需要 Python 3 和 Docker。从仓库根目录运行以下命令。脚本使用按摘要固定的 MySQL 官方镜像 `8.4.13.1`，容器的服务器 RPM 版本为 `8.4.13.1`，`SELECT VERSION()` 返回 `8.4.13`。脚本禁用容器外部网络，只从容器内连接测试数据库。退出时清理容器和临时数据卷。

```sh
python3 labs/mysql-json-table-shipment-fees/verify.py
```

实验核对了七条费用明细及其原数组序号。第一单保险费 4.25、运费 12.30，合计 16.55。第二单手续费 2.00、折扣 -0.25，合计 1.75。第三单含一个缺失的金额和一个显式 JSON `null` 金额，需复核的金额共两项。

| 发货单 | 对账总额 | 缺失字段 | 待确认金额 |
| --- | ---:| ---:| ---:|
| shipment-101 | 16.55 | 0 | 0 |
| shipment-102 | 1.75 | 0 | 0 |
| shipment-103 | NULL | 1 | 2 |

[bad-contract.sql](bad-contract.sql) 另外传入一份语法合法的 JSON，其中 `amount` 是 `{"state":"pending"}`。实测 `JSON_VALID` 返回 1，`JSON_TABLE` 的金额转换返回 `3666 (2203F)`。可以据此区分 JSON 语法校验和金额字段校验。

## 官方资料

- [MySQL 8.4 JSON_TABLE 函数](https://dev.mysql.com/doc/refman/8.4/en/json-table-functions.html)
- [MySQL 8.4 JSON 数据类型](https://dev.mysql.com/doc/refman/8.4/en/json.html)
- [MySQL 8.4.13.1 版本说明](https://dev.mysql.com/doc/relnotes/mysql/8.4/en/news-8-4-13-1.html)
- [MySQL Docker 官方镜像](https://hub.docker.com/_/mysql)

<a id="exact-cents"></a>

## 费用带三位小数，为什么严格转换也会出账？

**解决什么问题？** 同一张物流账单上报运费 ¥12.345 和折扣 −¥0.25。合同只允许到分。直接把 JSON 拆成两位小数，即使用 `ERROR ON ERROR`，MySQL 也可能只警告并给出 ¥12.10，后台因此误把未核定账单当成已核对。

**怎么使用？** 对已识别批次的单币种费用，在原始 JSON 表建立唯一批次 ID。先用 `JSON_TABLE` 取真实数组下标，再从原 JSON 取值、判断类型和金额范围。通过后才转 `DECIMAL(12,2)`，[完整查询](exact-fees.sql)同一条语句给出总额与异常项数。最小建表：

```sql
CREATE TABLE fee_batch (
  batch_id INT PRIMARY KEY,
  payload JSON NOT NULL
) ENGINE=InnoDB;
```

1. 本例的合同只接收 JSON 数值；不自动接收上面宽松教程里的字符串折扣。按 MySQL 保存后的数值表示，整数部分最多十位、小数最多两位、允许负折扣，不猜额外的小数舍入规则。这不是对供应商原始字节的校验：JSON 列可能规范化小数、指数、重复键等。要精确保留原写法，先存原响应并在入库前校验，或约定直接传整数分。
2. 单条费用缺失、为 null、类型不符或超精度，本批 `BAD_FEE`，整批总额为 NULL。费用数组字段缺失或形状错误是 `BAD_ARRAY`，也不出账。仅在接口合同明确“空数组代表已确认无费用”时，才把显式 [] 当 0；明确数值 0 是有效项。
3. 只在 `READY` 时消费总额。查错用批次号与数组位置回到原始回调。例程未合并同一运单的重复通知或多版本、没有判断币种和账单是不是已齐全；这些应由业务入口另行确认。

Linux x86_64、非 root，准备 Python 3/pip、curl、dpkg-deb、sha256sum。从仓库根运行：

```sh
sh labs/mysql-json-table-shipment-fees/verify-exact.sh
```

[验证](verify_exact.py)在 MySQL 8.0.46 中用严格 SQL 模式实测。对照转换仍给 12.10 与警告，门禁拒绝 12.345，正常 12.30 − 0.25 得 12.05。10 组账单同时核对超范围、空数组、缺数组、零元、缺值、显式 null、错误类型和接近十位金额上限的 1 分差。未验证真实承运商、原始报文字面格式、其他币种或跨版本接入。

参考 [MySQL 8.0 JSON_TABLE](https://dev.mysql.com/doc/refman/8.0/en/json-table-functions.html) · [JSON 类型函数](https://dev.mysql.com/doc/refman/8.0/en/json-attribute-functions.html)。

<a id="raw-fee-bytes"></a>

## 物流原报文出现重复金额字段或隐藏的次分，先验原文再入库

**解决什么问题？** 老入口只查 MySQL JSON 列。原回调同一费用同时写了 12.30 和 19.30，入库后只剩后者；另一个原文 12.30000000000000001 入库后可显示为 12.30。存后再写 SQL，两笔都可能是 `READY`，却无法证明原回调符合到分合同。

**怎么用？** 在 HTTP 回调读取原始字节、完成身份及合同选择后，把原字节交给 [accept(db, batch_id, raw)](raw_fees.py)，不要把框架解析后的 Map 重新序列化后再验。Python 以对象键值对检测重复，金额保留 JSON 数字 token，验证只接受普通十进制、最多两位小数且数值类型正确，再用整数运算转分。合同只接 CNY；允许负折扣，显式空数组表示确认无费用。入口用示例的 64 KiB 与 1000 项限制，生产要在读请求体前限制输入。MySQL [同一张事务回执](raw-receipt.sql)保存原件、规范化整数分数组和已核对总额；报表用 `JSON_TABLE` 展开分值和原序号。不让未经核对的回调直接写报表。

1. 调用者先在承运账户内分配稳定批次标识。本例用一个已隔离命名空间内的整数主键。校验失败不写账；提交失败原号可重试。
2. 同号且逐字节一致返回原总额；同号不同正文（包括只改空白）记冲突，不覆盖。合法更正走新修订，不在回执上直接改原文。本例未实现拒收件留档；如需保留，要放业务隔离审计区，不能让它成为入账事实。
3. 若上游可以直接签发整数分，优先改合同并限制范围；若只能拿到已规范化的 JSON，就只能做[存后金额门禁](#exact-cents)，不能倒推已丢失的原文。

```sh
# Linux x86_64 普通用户、Python 3 / pip、curl、dpkg-deb、sha256sum
sh labs/mysql-json-table-shipment-fees/verify-exact.sh --raw
```

2026-12-22 OpenAI 云端 Debian 13 x86_64、MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。真实 MySQL 的存后门禁读出 19.30 和 12.30；原件门禁拒绝两笔以及指数、字符串、null 和其他币种；异常提交前另一连接看不到记录且事后仍零。更正后明细 1230 与 −25 分，合计 1205，重放不改账、同号换件拒绝。仅验证单库小批合成请求，不含 HTTP 签名、承运商 API、空数组的实际协议来源、长批性能、并行生产者或跨库。

参考 [MySQL JSON 常规化](https://dev.mysql.com/doc/refman/8.0/en/json.html)、[JSON_TABLE](https://dev.mysql.com/doc/refman/8.0/en/json-table-functions.html)、[Python JSON 解码入口](https://docs.python.org/3/library/json.html#json.loads)。
