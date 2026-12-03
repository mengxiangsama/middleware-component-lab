# Elasticsearch 用读写别名切换商品索引

## 在项目中解决什么问题

商品搜索要为标题增加精确匹配字段。查询服务和商品同步服务继续使用 `products-live` 这个地址。先建新版索引并复制存量商品，再用一次 Elasticsearch 别名 API 请求把搜索和写入切换到 `products-v2`。旧索引可按商品 ID 核对切换前的值。[Elasticsearch 别名](https://www.elastic.co/docs/manage-data/data-store/aliases)

## 怎么接入

1. 搜索服务用 `products-live/_search` 查询。商品同步服务以稳定 SKU 为文档 ID，通过 `PUT /products-live/_doc/{sku}?require_alias=true` 写入商品。创建别名时给当前目标设置 `is_write_index: true`。[Index API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-index)
2. 创建新版索引和 Mapping。本例给 `title` 增加 `keyword` 子字段 `title.raw`，通过 `_reindex` 把旧索引的存量复制到新索引，核对创建数量和商品内容。测试在复制到切换期间暂停写入。线上若业务库通过 Kafka 持续产生商品变更，同步服务要在切换前追平增量，涵盖新增、更新和删除。若随后切回旧索引，也要同步切换后产生的变更。[Reindex API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-reindex)
3. 用同一次 `POST /_aliases` 原子地移除旧索引别名并添加新索引别名。用在移除操作里的 `must_exist: true` 确保旧指向存在。切完用 `GET /_alias/products-live` 核对唯一目标，再用正常读写入口验证。[批量更新别名](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-indices-update-aliases)

```json
{
  "actions": [
    {"remove": {"index": "products-v1", "alias": "products-live", "must_exist": true}},
    {"add": {"index": "products-v2", "alias": "products-live", "is_write_index": true}}
  ]
}
```

## 怎么运行和验证

下载 Elasticsearch 9.5.7 原生发行包，核对同一平台的官方 SHA-512 文件再解压。准备 Python 3，在仓库根目录运行。[官方下载](https://www.elastic.co/downloads/elasticsearch)

```sh
python3 labs/elasticsearch-index-alias/verify.py /path/to/elasticsearch-9.5.7
```

[验证脚本](verify.py)用发行包自带的 JDK 在环回地址启动临时单节点。配置、数据和日志都在临时目录，退出时停止节点并清理。临时节点仅可经环回地址访问，并关闭安全和磁盘水位检查。

| 操作 | 核对结果 |
| --- | --- |
| 通过别名写入并搜索 `SKU-101` | 写入响应和搜索结果都指向 `products-v1`，库存为 5 |
| `_reindex` 同步存量 | 新索引创建 1 条商品，按 ID 查询库存为 5 |
| 在一个请求中切换别名 | 别名唯一读写目标为 `products-v2`，`title.raw` 精确搜索可找到商品 |
| 沿用别名把库存改成 9 | 写入与搜索都指向 `products-v2`，直接按 ID 查 `products-v1` 仍为 5 |

在 macOS ARM64、Python 3 和 Elasticsearch 9.5.7 上实测通过。该实验覆盖本地索引复制、别名切换和切换后读写校验。[Elasticsearch 9.5.7 发行记录](https://github.com/elastic/elasticsearch/releases/tag/v9.5.7)
