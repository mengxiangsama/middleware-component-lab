# Restic 快照分组：保留同一导出路径的月结报表

**解决什么问题？** 日报和月结都覆盖同一个 `export/shipment.csv`；快照打了不同标签，但 Restic 默认按主机和路径分组。若不分开预览，`--keep-last 1` 可能只保留晚一点的日报，把需要复核的月结列入待删。

**怎么用？** 在备份时用稳定标签标明报表系列，保留策略先用 `forget --dry-run` 预览。若两个系列用相同策略，可以按 `host,paths,tags` 分组；若保留周期不同，可按标签分别预览各自的策略。先确认需保留的明确快照 ID，并实际恢复核对。

## 最小接入

假设已用合规的凭据配置了 Restic 仓库，两个作业在导出成功后用自己的固定标签提交快照。下面的命令只预览，不删除快照：

```sh
# 同主机、相同目录，标签分别为 daily 和 month-end。
restic forget --dry-run --keep-last 1 --json
restic forget --dry-run --keep-last 1 --group-by host,paths,tags --json
restic forget --dry-run --keep-last 1 --tag month-end --json
```

在 `keep`、`remove` 中逐个核对待保留和计划移除的 ID。按标签分组使用的是**整组标签**，不要把每天变化的作业号也放进分组标签而意外将每次运行分成一组。不要把预览里的 `remove` 当作已执行结果。保留数只是示例，不表示财务或合规所需周期。脱离生产库练习；不要对未知快照执行删除或清理。

## 实测

依赖 Restic 0.20.0 和 Python 3.9+，不需要容器或第三方 Python 包。只使用脚本创建的临时本地仓库和合成报表，模拟同路径的两份日报及两份月结：

```sh
python3 -B labs/restic-shipment-retention-groups/verify.py /absolute/path/to/restic
```

- 默认分组保留最新日报；两份月结均出现在计划移除列表。
- 增加 `tags` 后分别保留最新日报和最新月结；只过滤 `month-end` 时日报不在计划范围内。
- 按 ID 把最新月结恢复到新目录并核对字节，月结是 11 件，当前日报是 13 件。预览后四份快照实际仍在。未执行正式删除或对象存储恢复。

参考 [Restic 保留规则、预览和分组](https://restic.readthedocs.io/en/stable/060_forget.html) · [恢复](https://restic.readthedocs.io/en/stable/050_restore.html) · [v0.20.0 实现](https://github.com/restic/restic/blob/v0.20.0/cmd/restic/cmd_forget.go)。
