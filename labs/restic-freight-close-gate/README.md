# Restic：月结备份有快照 ID，也不能少了运费回执

## 这个组件在项目中解决什么问题

供应商月结要一起保存运费 CSV 和物流回执 CSV。回执文件读失败时，Restic 可能仍存下其他文件并产生快照 ID；直接恢复 `latest` 就会拿到有金额但缺凭证的一批。应保留已核对的旧快照用于历史复核，本轮缺件时显示未完成，不把旧版伪装成新的月结。

## 怎么使用

1. 导出作业先固定不可变的批次目录，由业务侧生成应有文件名及 SHA-256 清单。清单单独保存，不能从实际备份获得的文件反推应有文件。
2. 调用 `restic backup --json --tag freight-close <批次目录>`。保留进程退出码；如果经由管道，不能只看日志解析器是否成功。退出码不为 0 就拒绝更新通过记录，即使 JSON 有 `snapshot_id`。例如读取部分输入失败退出 3。
3. 退出 0 后按返回的快照 ID 恢复到独立目录，核对文件名和字节摘要，再记录本次业务批号与通过的快照 ID。业务入口按这个 ID 恢复，不查 `latest`。若补齐后重跑，应再次核对，不能把原不完整快照改标为通过。

[可运行示例](verify.py)只用本机临时 Restic 仓库，输出通过的 ID 记在一份局部原子替换的文件。用于多进程发布时，另用数据库事务保护批号单调更新和原批次查证，并设置同快照的保留策略。只想做底层仓库完整性检查时可用 `check --read-data`，但它不判断业务回执是否齐全。

### 运行与验收

依赖 [Restic 0.20.0](https://github.com/restic/restic/releases/tag/v0.20.0)、Linux 普通用户及 Python 3.9+ 标准库。不要用 root：权限实验必须真正读不到文件。仓库根执行：

```sh
python3 -B labs/restic-freight-close-gate/verify.py /absolute/path/to/restic
```

Debian 13.7 x86_64、Python 3.12.16，真实本地仓库，重复运行两次：

| 情况 | 实际结果 |
| --- | --- |
| 回执没读权限 | backup 退出 3 但产出 ID，latest 恢复 ¥13.45 却缺回执；`check --read-data` 通过 |
| 回执根本不在备份目录里 | backup 退出 0；核对恢复后的清单仍拒绝，旧版 ¥11.20 的通过记录未改 |
| 补齐相同批次后重试 | 恢复两份文件并核对 SHA-256，通过记录切到 ¥13.45；仍可按旧 ID 恢复 ¥11.20 |

未验证云对象存储、多发布者、断电恢复、保留/删除策略或真实供应商对账。Restic 不替代业务封账，也不保证导出作业正确计算了金额。

参考：[备份退出码与 JSON](https://restic.readthedocs.io/en/stable/040_backup.html) · [按 ID 恢复](https://restic.readthedocs.io/en/stable/050_restore.html) · [0.20.0 backup 实现](https://github.com/restic/restic/blob/v0.20.0/cmd/restic/cmd_backup.go)。
