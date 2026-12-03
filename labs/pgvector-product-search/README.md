# PostgreSQL + pgvector 查找当前门店的相似商品

## 在项目中解决什么问题

商品详情页要展示当前门店、当前仓库下仍可售的相似商品。PostgreSQL 保存商品、门店、仓库和上架状态，pgvector 为同一张表提供向量字段和余弦距离。应用把已有的商品向量写入表，再传入来源 SKU 和从授权上下文取出的门店、仓库，数据库一次返回符合营业范围的 Top K。

例如 east 仓的相机三脚架详情页只展示该门店 east 仓可售的候选。另一门店或 west 仓的三脚架即使向量完全一样，也不会排到推荐里。实验使用固定的三维向量验证查询行为，接入时用统一模型为参与检索的商品生成向量，字段维度与该模型输出一致。[pgvector 使用说明](https://github.com/pgvector/pgvector/tree/v0.8.7#getting-started)

## 怎么使用

1. 在应用数据库启用 `CREATE EXTENSION vector`。实验用 `vector(3)` 存储商品向量，约束向量范数大于零，以便计算余弦距离。用普通 B-tree 部分索引支持可售商品的门店和仓库筛选。[建表与测试数据](setup.sql) · [PostgreSQL 部分索引](https://www.postgresql.org/docs/19/indexes-partial.html)
2. 应用绑定 `source_sku`、`shop_id`、`warehouse_id`、`top_k`。使用相同的门店、仓库和可售条件限定来源商品与候选，排除来源 SKU。查询中的 `:'变量名'` 是 `psql` 的参数写法，业务代码要用驱动的绑定参数。[完整查询](search.sql) · [pgvector 条件筛选](https://github.com/pgvector/pgvector/tree/v0.8.7#filtering)
3. 用 `<=>` 计算余弦距离，距离越小越相似。按原始距离升序，同距离按 SKU 排序，再限制行数。本例显示 6 位小数，排序仍用完整距离。实验采用精确查询，未创建近似向量索引。[距离运算符](https://github.com/pgvector/pgvector/tree/v0.8.7#querying) · [PostgreSQL ORDER BY](https://www.postgresql.org/docs/19/queries-order.html)

`商品页 → PostgreSQL 筛除不可售或不在范围内的商品 → pgvector 按余弦距离排序`

## 怎么运行和验证

需要 Docker 和 OpenSSL。在仓库根目录运行。脚本使用固定镜像摘要启动官方 pgvector 0.8.7 + PostgreSQL 19 容器，关闭容器外部网络、不映射端口，使用临时文件系统存储数据。脚本退出时移除该容器。[pgvector 官方镜像](https://github.com/pgvector/pgvector/tree/v0.8.7#docker)

```sh
sh labs/pgvector-product-search/verify.sh
```

用 `sku-seed` 查询 `shop-a` 的 `east` 仓，核对真实 PostgreSQL 返回。

| 排名 | SKU | 余弦距离 |
| --- | --- | ---: |
| 1 | `sku-a` | 0.200000 |
| 2 | `sku-b` | 0.200000 |
| 3 | `sku-c` | 0.400000 |

脚本先确认数据里有三个与来源距离为 0 的候选，分别属于其他门店、其他仓库和已下架状态，再核对这三条被排除。将 `top_k` 改成 1 仍返回 `sku-a`。访问不到来源商品时，其他门店、其他仓库和已下架的来源三个测试均返回空结果。

2026-12-03 在 macOS 26.5 ARM64、Docker Engine 27.3.1 上实测。数据库返回 PostgreSQL 19.0，已启用 pgvector 0.8.7，以上排序、距离和可见性断言全部通过。
