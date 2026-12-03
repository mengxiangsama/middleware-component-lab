# Restic 恢复发货对账导出的历史版本

仓库对账任务重算 CSV 后，会覆盖同名文件。要核对之前发送的报表，可以把每次导出保存到 Restic 仓库，再按快照 ID 恢复当时的文件。恢复到单独目录后，可以逐字节核对历史导出和当前版本。

| 组件 | 在项目里的用法 |
| --- | --- |
| 发货对账任务 | 将本次结算结果导出为 CSV，再把导出目录交给备份任务。 |
| Restic | 将目录保存为加密备份快照。用 `snapshots` 查询快照，用 `restore` 取回所需版本。 |
| 复核或恢复任务 | 将快照恢复到单独目录，核对文件内容和备份仓库完整性。 |

## 接入步骤

1. 在备份任务的环境中设置 `RESTIC_REPOSITORY` 和 `RESTIC_PASSWORD`，然后用 `restic init` 创建仓库。示例使用本机临时仓库和随机生成的密码。
2. 完成报表导出后，用 `restic backup --tag shipment-reports <导出目录>` 记录快照。用 `restic snapshots --tag shipment-reports` 查找版本。
3. 用 `restic restore <快照ID>:<导出目录> --target <恢复目录>` 恢复指定快照中的导出目录。用 `latest` 可选择最新匹配的快照，复核历史报表时使用保存下来的快照 ID。
4. 用 `restic check --read-data` 检查仓库并读取备份数据，定期实测能否恢复所需文件。

## 运行与验证

需要 Python 3。以下命令以 macOS ARM64 为例，校验并解压 Restic 0.20.0 的官方发行文件，随后在临时目录验证。其他平台可传入对应的 Restic 可执行文件。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  asset=restic_0.20.0_darwin_arm64.bz2
  release=https://github.com/restic/restic/releases/download/v0.20.0

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' 0962c515acd9fb6937a658e9d8505200f72a6a0c6a2d334c0290b8002377dfb7 "$asset" |
      shasum -a 256 -c
    bzip2 -dc "$asset" > restic
    chmod +x restic
  )
  python3 labs/restic-shipment-report-restore/verify.py "$runtime_dir/restic"
)
```

脚本创建两个包含不同 CSV 内容的真实快照，并分别恢复到新目录。历史版本的 `shipment-101` 成本为 1120 分；最新版本更正为 1345 分，并多一条 890 分的 `shipment-102`。脚本逐字节核对两个恢复结果和当前源文件。仓库数据检查通过，使用错误密码列快照时 Restic 拒绝访问。

## 官方资料

- [Restic v0.20.0 发行说明](https://github.com/restic/restic/releases/tag/v0.20.0)
- [Restic 本地仓库初始化](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html)
- [Restic 快照恢复](https://restic.readthedocs.io/en/stable/050_restore.html)
- [Restic 仓库数据检查](https://restic.readthedocs.io/en/stable/045_working_with_repositories.html)
