# Goose 在 SQLite 发货迁移失败时回滚变更

给发货任务添加跟踪状态时，一次迁移通常要先新增字段，再补全已有记录。如果补全步骤失败，应用重新启动前需要核对表结构和迁移记录。Goose 的 SQL 迁移默认在事务内执行，SQLite 可以把本例的新增列和数据语句一起回滚。

| 组件 | 在项目中的用法 |
| --- | --- |
| Goose | 按版本执行 SQL，使用 `goose_db_version` 记录完成状态。 |
| SQLite | 保存发货表以及迁移记录，在同一次事务中提交或回滚本例里的 DDL 和 DML。 |
| 发货服务部署 | 构建应用前后用同一套版本化 SQL 升级数据库。失败后先复核结构和迁移记录，再处理未完成版本。 |

## 接入步骤

1. 使用 [第一版迁移](migrations/00001_create_shipments.sql) 创建发货表并写入原记录。CLI 可以用 `up-to 1` 部署到版本 1。
2. 第二版先新增 `tracking_status`，再补充已有发货记录。验证脚本先在临时迁移目录放入[失败对照](fixtures/00002_failure.sql)，用重复主键让第二条 SQL 出错。
3. 从另一个 SQLite 连接查表结构、业务数据和 `goose_db_version`。确认第二版未登记后，用[正确的第二版](migrations/00002_add_tracking.sql) 更新已有记录，再次运行 `up`。
4. 保留已完成的版本脚本。在项目库或其他数据库上，先核对具体 DDL 是否支持事务，并在对应数据库版本演练失败后的结果。

## 运行与验证

需要 Python 3 和 Goose v3.30.2。macOS ARM64 可以从官方发行页下载并校验，随后在临时目录验证。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  curl -fsSL https://github.com/pressly/goose/releases/download/v3.30.2/goose_darwin_arm64 -o "$runtime_dir/goose"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' 3254eac36eb103683f097594974af043033fc2e63553c745678b327fbf26e892 goose |
      shasum -a 256 -c
    chmod u+x goose
  )
  python3 -B labs/goose-shipment-migration/verify.py "$runtime_dir/goose"
)
```

[验证脚本](verify.py) 核对以下状态，退出后清理临时 SQLite 文件。

| 阶段 | 结构和数据 | 已登记版本 |
| --- | --- | --- |
| 应用第一版 | 发货单 101 为 `READY` | 0、1 |
| 第二版发生主键冲突 | 新列回滚，发货单 101 保留 | 0、1 |
| 修正第二版并重复执行 `up` | 新列为 `PENDING_LABEL`，原记录仍只有一条 | 0、1、2 |

## 官方资料

- [Goose v3.30.2 发行说明](https://github.com/pressly/goose/releases/tag/v3.30.2)
- [Goose SQL 迁移和事务注解](https://github.com/pressly/goose/tree/v3.30.2#sql-migrations)
- [SQLite 事务](https://sqlite.org/lang_transaction.html)
