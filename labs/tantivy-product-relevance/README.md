# Tantivy 用字段权重调节商品搜索顺序

## 在项目中解决什么问题

本地商品运营工具要按关键词同时搜索商品标题和描述。名称里直接出现关键词的商品可以在默认搜索里优先显示。查看商品材质或用途时，可以提高描述字段的权重，并把命中的描述片段一并返回。Tantivy 通过 Python 绑定在应用进程内管理索引、计算相关性和生成摘要。

## 怎么接入

1. 从商品表读取 SKU、标题和描述，写入 Tantivy。用 `SchemaBuilder` 为标题和描述建全文索引，并保留原始文本供结果展示。每批写完调用 `writer.commit()`，在读取前用 `index.reload()` 让新建的搜索器看到已提交的数据。[Tantivy Python 项目](https://github.com/quickwit-oss/tantivy-py)
2. 用 `index.parse_query()` 让关键词匹配 `title` 和 `description`，通过 `field_boosts` 给两个字段设置权重。默认商品搜索使用标题 6、描述 1。描述优先的查询把两个权重互换。同一个索引可以用不同的权重查询。[Python 查询 API](https://tantivy-py.readthedocs.io/en/latest/api/tantivy/tantivy.html)
3. 对需要展示的搜索命中，用 `SnippetGenerator.create(searcher, query, schema, "description")` 生成描述摘要，再用 `snippet_from_doc(...).to_html()` 取得包含高亮的片段。[Tantivy SnippetGenerator](https://docs.rs/tantivy/latest/tantivy/snippet/struct.SnippetGenerator.html)

## 怎么运行和验证

使用 Python 3.11 及以上版本。在 Python 虚拟环境中，从仓库根目录运行。

```sh
python3 -m pip install -r labs/tantivy-product-relevance/requirements.txt
python3 -B labs/tantivy-product-relevance/verify.py
```

[验证脚本](verify.py)在临时目录写入三笔商品，查询词固定为 `steel`。其中 `bottle-01` 在标题命中，`carrier-02` 在描述命中，`rack-03` 不命中。索引目录在进程退出时清理。

| 查询或操作 | 核对结果 |
| --- | --- |
| 标题 6，描述 1 | 依次返回 `bottle-01`、`carrier-02` |
| 标题 1，描述 6 | 依次返回 `carrier-02`、`bottle-01` |
| 为描述优先的首条结果生成摘要 | 得到 `<b>Steel</b> shell for cold storage` |

在 macOS ARM64、Python 3.13.7 和 Tantivy Python 0.27.0 上实测通过。实验核对固定样本中的顺序和高亮。实际商品搜索可用业务查询样本评估字段权重。[Tantivy Python 0.27.0 发布记录](https://github.com/quickwit-oss/tantivy-py/releases/tag/0.27.0)
