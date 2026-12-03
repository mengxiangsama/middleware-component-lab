# SpiceDB + 仓库业务服务按员工团队授权

## 在项目中解决什么问题

仓库系统需要按仓库和操作决定员工权限。查看组只查本仓的发货数据，管理组还可以更新数据。SpiceDB 保存员工与团队、团队与仓库的关系，业务服务在处理请求时按实际员工、仓库和操作查询权限。[SpiceDB Schema](https://authzed.com/docs/spicedb/concepts/schema) · [权限查询](https://authzed.com/docs/spicedb/concepts/querying-data)

## 两个组件怎么一起用

1. 按 [warehouse.zed](warehouse.zed) 创建 `employee`、`team` 和 `warehouse`。仓库的 `reader` 与 `manager` 引用 `team#member`，表示对应团队的成员集合。`view = reader + manager` 允许两组查看，`write = manager` 允许管理组修改。[Subject Relations](https://authzed.com/docs/spicedb/concepts/schema#subject-relations)
2. 管理服务用 `WriteRelationships` 写入员工所属团队，以及仓库关联的查看组和管理组。业务服务从已认证的会话取得员工 ID，再以员工、仓库和操作调用 `CheckPermission`。HTTP 调用成功后，应用按响应的 `permissionship` 决定能否继续处理业务请求。[写入关系](https://authzed.com/docs/spicedb/concepts/relationships) · [HTTP API](https://authzed.com/docs/spicedb/api/http-api)
3. 撤销某位主管时，删除他的团队成员关系。在撤销写入成功后，测试使用 `consistency.fullyConsistent: true` 重新检查原操作。业务流程也可以保存写入返回的 ZedToken，对相关检查指定至少和该修订一样新。[权限一致性](https://authzed.com/docs/spicedb/concepts/consistency)

## 怎么运行和验证

准备 macOS ARM64、Python 3 和 `curl`，在仓库根目录运行。命令下载并校验官方 SpiceDB v1.57.1。验证脚本用内存数据存储，在随机回环端口启动 gRPC 和 HTTP 接口，执行真实的写入与权限检查。退出后清理服务和临时目录。[SpiceDB v1.57.1 发布包及摘要](https://github.com/authzed/spicedb/releases/expanded_assets/v1.57.1) · [内存与其他数据存储](https://authzed.com/docs/spicedb/concepts/datastores)

```sh
(
    set -e
    runtime_dir=$(mktemp -d)
    trap 'rm -r -- "$runtime_dir"' EXIT
    (
        cd "$runtime_dir"
        archive=spicedb_1.57.1_darwin_arm64.tar.gz
        curl -fsSLO --retry 3 --retry-all-errors "https://github.com/authzed/spicedb/releases/download/v1.57.1/$archive"
        printf '%s  %s\n' '42e5026ad728ba5b08e87d59a5c4b4284e10e76c3cad4b26fd805d41f95fca2c' "$archive" | shasum -a 256 -c -
        tar -xzf "$archive" spicedb
    )
    python3 -B -u labs/spicedb-warehouse-permissions/verify.py --binary "$runtime_dir/spicedb"
)
```

已有官方可执行文件时，运行 `python3 -B -u labs/spicedb-warehouse-permissions/verify.py --binary /path/to/spicedb`。2026-12-03 在 macOS 26.5 ARM64、Python 3.13.7 和 SpiceDB v1.57.1 上，两次独立验证通过。

| 关系状态 | 实测结果 |
| --- | --- |
| `reader-101` 属于东仓查看组 | 可以查看东仓，修改东仓和查看西仓均拒绝。 |
| `manager-102` 属于东仓管理组 | 可以查看和修改东仓，修改西仓被拒绝。 |
| `manager-103` 属于西仓管理组 | 可以修改西仓。 |
| 删除 `manager-102` 的东仓管理组成员关系 | 两项东仓权限在 `fullyConsistent` 查询中均被拒绝，查看组员工仍可以查看东仓。 |
