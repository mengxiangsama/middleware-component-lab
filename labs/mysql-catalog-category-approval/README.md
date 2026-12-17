# MySQL：商品类目建议确认前，核对商品与类目版本

## 解决什么业务问题？

运营预览到「球星签名收藏卡 → 球星卡」，等到点击确认时，商品标题可能已被同事修改，或者球星卡已移到另一条分类路径。类目编号仍存在、结构化输出也仍合法，但旧建议不应写回商品。预期：过期建议不改商品，未变的建议可由运营确认，网络重试同一预览号只返回原结果。

## 建议怎么使用？

用 scikit-learn 字符 TF-IDF 生成候选，用 MySQL/InnoDB 保存预览依据和人工确认结果。可以换成 Spring AI 结构化输出、规则匹配或人工录入，写入前的 MySQL 校验不变。已有类目直接人工改派的入口也应核对商品修订；只有完全不保存结果的浏览页可以不建确认协议。

1. 后端用单个快照读商品标题、商品版本和有效类目的语义版本，释放数据库连接再推理。示例用一个 SQL 查询小目录；大目录可以用不可变词表和短只读快照，不要为了推理一直占事务。
2. 高相似候选返回预览，保存服务端生成的预览号、商品 ID/版本、候选类目代码/版本；低分、冲突或目录不足时走人工复核，不允许直接确认。不要等模型返回才拿最新版本补签旧输入。
3. 商品确认接口只接受预览号。先在应用层鉴权并校验商品、预览归属；再按「预览 → 商品 → 目标类目」顺序锁行，重新检查商品、类目版本及有效状态；同一事务更新类别、递增商品版本、保存确认回执。首次确认和历史回执查询是两种语义，回执不表示类目现在仍有效。
4. 返回过期时提示「资料已变，请重新预览」，类目停用时要求重新选。写业务数据的各个入口都必须推进相关版本：标题、分类依据或已有归类改动推进商品版本；改归属路径、分类规则或可用性推进目标类目语义版本，包括受祖先变动影响的条目。如果运行时还要求最新的候选排序，则需要额外比较候选集或模型版本。本例按目标是否仍适用来裁决，不限制无关分支编辑；将纯展示改名视为不改变语义是本例的业务策略。

### 运行及核对

非 root，Python 3.11+、pip、curl。Linux x86_64 需要 dpkg-deb、sha256sum 和脚本下载的 libaio。macOS arm64 需要 tar 和 shasum。脚本为独立测试下载并校验 MySQL 8.0.46，安装 PyMySQL 1.1.2，只连接临时实例。用虚拟环境安装依赖。连接断开时生产端应查同一预览回执再重试，不应生成新确认号；生产接入还需补授权、超期/归档、有限死锁重试和错误响应。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r labs/sklearn-catalog-category-review/requirements.txt
sh labs/mysql-catalog-category-approval/verify.sh
python -B -m unittest discover -s labs/sklearn-catalog-category-review -v
```

[表结构与夹具](schema.sql) · [确认事务](approval.py) · [真实连接实测](verify_approval.py) · [运行脚本](verify.sh)。验证期间可用独立连接核对 `product.rev, product.category` 与 `preview.approved_rev`，测试退出会删除数据。

| 对照 | 预期账面结果 |
| --- | --- |
| 读取商品版本 4 后、生成预览前标题变为版本 5 | 旧预览被拒；商品仍未归类 |
| 同一个有效类目被重新归到另一条路径；之后又被停用 | 分别报告过期、停用，不落库 |
| 改类目的事务已持锁但未提交 | 确认真实等待该主键记录；新规则提交后拒绝，仍无归类 |
| 无关类目改版、目标类目仅改显示名 | 新预览仍可确认 |
| 商品和回执写入后、提交前注入失败 | 两者一起回滚；重试仅归类一次 |
| 两份预览同商品版本、重复确认原号 | 依次测试：先确认者保存 `cards/rev 6`，另一份过期；原号重复确认仍是那一张回执 |
| 陌生标题的相似度不足 | 无可确认预览，进入人工复核 |

2026-12-16，北京时间 18:00 轮，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB，PyMySQL 1.1.2 回环 TLS，scikit-learn 1.8.0。只用合成目录，未接实际商城、LLM、Spring AI、生产权限或压测，也未执行真实商品发布。

参考：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[InnoDB 8.0.46 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0sel.cc)、[锁等待关系](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)、[scikit-learn 1.8 文本示例](https://scikit-learn.org/1.8/auto_examples/text/plot_document_classification_20newsgroups.html)、[Spring AI 结构化输出](https://docs.spring.io/spring-ai/reference/api/structured-output.html)。

<a id="mac-approval"></a>

### 在 Mac 上回归类目建议确认

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、scikit-learn 1.8.0、PyMySQL 1.1.2、MySQL Community 8.0.46/InnoDB 回环 TLS。运行上面的命令，先复用已校验的发行包，再通过[共享脚本](../mysql-commission-settlement/mysql-macos-env.sh)全新下载，结果一致。上表断言全部通过，观察到 `category PRIMARY record wait`，提交前回滚为 0 张回执，重新确认写入 `cards/rev 6` 与唯一回执，原号重放仍返回 6。临时实例退出并清理数据后输出 `temporary instance removed`。仅用合成数据，本次未重跑 Linux 分支，未接生产。排序器的[同名跨集检查](../sklearn-catalog-category-review/README.md#title-leakage)另在离线评估执行。
