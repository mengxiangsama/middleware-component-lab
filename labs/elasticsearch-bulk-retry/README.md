# Elasticsearch 批量索引商品与失败条目补写

## 在项目中解决什么问题

商品服务把多个 SKU 一次同步到 Elasticsearch。某条商品的库存字段可能不符合 Mapping，同批其他商品仍可写入。同步端需要读 Bulk 响应中的单条结果，修正失败数据后，只把失败条目放进下一批。

## 与业务库和 Kafka 一起使用

例如，商品服务在 PostgreSQL 同一个事务写入商品和 Outbox 事件。发布端把事件发送到 Kafka 后，索引消费者按 SKU 批量写 ES。对失败记录先保存 SKU、事件版本、原始数据和错误，再确认该批消费进度。对限流或暂时不可用的失败设置退避和重试上限，字段映射错误进入人工或自动修复流程。相同 SKU 可能多次更新，补写时还要按事件版本防止旧库存覆盖新值。以下实验验证的是同步消费者到 ES 的 HTTP 链路。[Outbox 示例](../debezium-postgres-outbox/README.md) · [写入版本控制](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-index)

## 怎么使用

1. 为商品建立 Mapping。实验中 `title` 是 `text`，`stock` 是 `integer`，并关闭库存字段的类型强制转换。每个商品用稳定的 SKU 作为文档 `_id`。[字段 Mapping](https://www.elastic.co/docs/manage-data/data-store/mapping)
2. 使用 `POST /{index}/_bulk` 和 `Content-Type: application/x-ndjson`，每个索引操作由一行动作和一行数据组成，最后一行也以换行结束。本例加 `refresh=wait_for`，以便在写入完成后立即验证搜索结果。[Bulk API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-bulk)
3. 收到响应后，读取 `errors`，按 `items` 中的 `_id`、`status` 和 `error` 区分成功与失败。映射错误需要先修正数据。本例把 `SKU-102` 的库存改成整数 0，只用该 SKU 生成下一批。[验证脚本](verify.py)

```ndjson
{"index":{"_id":"SKU-101"}}
{"title":"Coffee filter","stock":12}
{"index":{"_id":"SKU-102"}}
{"title":"Coffee grinder","stock":"out of stock"}
```

## 怎么运行和验证

下载并按官方校验文件核对 Elasticsearch 9.5.7 的原生发行包。准备 Python 3，在仓库根目录执行，将参数替换为解压目录。脚本使用自带 JDK，在环回地址启动单节点，临时保存配置、数据和日志，结束后自动停止并清理。[官方下载](https://www.elastic.co/downloads/elasticsearch)

```sh
python3 labs/elasticsearch-bulk-retry/verify.py /path/to/elasticsearch-9.5.7
```

本实验节点只监听环回地址，并为临时测试关闭了安全功能和磁盘水位检查。业务集群接入时沿用自身的认证、TLS 和磁盘策略。

| 操作 | 核对结果 |
| --- | --- |
| 第一次写入两笔商品 | Bulk 返回 HTTP 200，`errors=true`。SKU-101 状态 201，SKU-102 状态 400，错误指向 `stock`。 |
| 搜索 `coffee` | 只返回 SKU-101。 |
| 修正 SKU-102 后再次提交 | 本批只含 SKU-102，状态 201，`errors=false`。 |
| 再搜索 `coffee` | 两笔商品都可查到。SKU-101 的 `_version`、`_seq_no` 和 `_primary_term` 保持一致。 |

## 官方资料

- [Elasticsearch 9.5.7 发行记录](https://github.com/elastic/elasticsearch/releases/tag/v9.5.7)
- [Bulk 单条响应结构](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-bulk) · [索引刷新参数](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/refresh-parameter)
