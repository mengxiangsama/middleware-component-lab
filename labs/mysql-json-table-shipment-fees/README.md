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
