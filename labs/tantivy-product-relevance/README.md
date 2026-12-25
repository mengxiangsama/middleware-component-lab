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

<a id="title-scope"></a>
## 只搜标题，为什么还会看到描述命中？

商品运营只查标题单词时，在查询入口调用 [title_term](verify.py)，用固定字段构造词项。想同时找标题和材质描述时沿用前面的加权查询。两者共用同一索引。若要字面子串或中文分词，先比较[商品搜索场景](../../docs/scenarios/product-title-search.md#title-scope)中的其他方案。

1. 本例只接收 1 至 32 个 ASCII 字母或数字，转小写后匹配默认分析器产生的完整词项。输入不合约就提示改写，不回退到查询表达式。实测 `parse_query("description:steel", ["title"])` 仍会命中 carrier-02，默认字段不能限制显式字段。查询范围也不能代替商品权限检查。
2. 在单写者导入任务中按 raw SKU 删除旧文档、补写完整新文档、提交。使用 `index.reload()` 后新取的搜索器完成一次查询及文档读取。旧搜索器仍可读到旧标题。提交结果不明时先重读核实，仅在来源仍为同一版时重放，避免覆盖后来的改名。
3. 按上面的虚拟环境命令安装固定依赖，从仓库根运行 `python3 -B labs/tantivy-product-relevance/verify_scope.py`。核对[脚本](verify_scope.py)退出码 0 和下列输出。

```text
boosted=2 explicit-description=carrier-02 title-only=bottle-01
rename and replay: old-reader steel=1 fresh-title steel=0 travel=1 both-fields steel=2
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、tantivy 0.27.0，临时磁盘索引两次独立运行通过。把 bottle-01 从 Steel bottle 改成 Travel bottle，描述改为 Steel exterior。旧搜索器查标题 steel 仍命中，新搜索器只按标题查 steel 无结果，查 travel 仅一条。双字段查 steel 仍含两件商品。重复更新及原权重和高亮回归通过。未测并发写入、崩溃、中文和多词查询。

[查询解析源码](https://raw.githubusercontent.com/quickwit-oss/tantivy-py/0.27.0/src/index.rs) · [官方查询测试](https://raw.githubusercontent.com/quickwit-oss/tantivy-py/0.27.0/tests/tantivy_test.py)
