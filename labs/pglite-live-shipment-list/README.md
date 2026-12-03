# PGlite + PostgreSQL 查询订阅更新本机发货列表

仓库页面可以用 PGlite 在本机保存临时运单列表。业务操作更新本地数据库后，页面希望直接收到查询结果，无需自己定时刷新。PGlite 在进程内运行 WebAssembly PostgreSQL，`live` 扩展可以订阅 SQL 查询，在相关数据变化后重新返回结果。[PGlite Live Queries](https://pglite.dev/docs/live-queries)

| 组件 | 分工 |
| --- | --- |
| PGlite | 在本机运行 SQL 与事务，保存运单状态。 |
| `live.query` | 订阅只查询东仓的 SQL，提供首次结果和变更回调。 |
| 页面或调用方 | 将回调的数据替换成新的列表，在销毁页面时取消订阅。 |

## 怎么接入

1. 引入 `@electric-sql/pglite:0.6.1`，创建实例时用 `extensions: { live }` 加载扩展。本例使用内存数据库，结束时关闭实例。[PGlite 实例配置](https://pglite.dev/docs/api)
2. 调用 `database.live.query(sql, ["east"], callback)`，以仓库作为绑定参数，避免把其他仓的运单放进列表。首次列表由 `initialResults` 和回调提供。
3. 将相关变更放进一个 `database.transaction`。启动订阅后等待回调更新列表；使用完成后执行 `unsubscribe()` 并关闭连接。[PGlite Live Query API](https://pglite.dev/docs/live-queries#live-query)

## 怎么运行和验证

准备 Node.js 22+ 与 npm。从仓库根目录运行。安装和缓存放入临时目录，数据库留在进程内存中。

```sh
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r -- "$work_dir"' EXIT
    lab=labs/pglite-live-shipment-list
    for name in package.json package-lock.json verify.mjs; do
        cp "$lab/$name" "$work_dir/"
    done
    cd "$work_dir"
    export npm_config_cache="$work_dir/npm-cache"
    npm ci --ignore-scripts --no-audit --no-fund
    npm run verify
)
```

2026-12-03 在 macOS ARM64、Node.js 24.22.3 和 PGlite 0.6.1 上实测。[验证代码](verify.mjs) · [PGlite 0.6.1](https://www.npmjs.com/package/@electric-sql/pglite/v/0.6.1)

| 写入阶段 | 东仓订阅观察到的结果 |
| --- | --- |
| 初次订阅 | `SHIP-101 / PENDING`。 |
| 将东仓运单更新为 `CANCELLED` 后回滚 | 原值仍为 `PENDING`，回调没有出现撤销状态。 |
| 同一事务发货前打包并插入另一仓运单 | 提交前仍显示 `PENDING`。提交后收到 `SHIP-101 / PACKED`，西仓运单不在列表中。 |
