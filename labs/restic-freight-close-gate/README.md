# Restic：月结备份有快照 ID，也不能少了运费回执

## 这个组件在项目中解决什么问题

供应商月结要一起保存运费 CSV 和物流回执 CSV。回执文件读失败时，Restic 可能仍存下其他文件并产生快照 ID；直接恢复 `latest` 就会拿到有金额但缺凭证的一批。应保留已核对的旧快照用于历史复核，本轮缺件时显示未完成，不把旧版伪装成新的月结。

## 怎么使用

1. 导出作业先固定不可变的批次目录，由业务侧生成应有文件名及 SHA-256 清单。清单单独保存，不能从实际备份获得的文件反推应有文件。
2. 调用 `restic backup --json --tag freight-close <批次目录>`。保留进程退出码；如果经由管道，不能只看日志解析器是否成功。退出码不为 0 就拒绝更新通过记录，即使 JSON 有 `snapshot_id`。例如读取部分输入失败退出 3。
3. 退出 0 后按返回的快照 ID 恢复到每次新建的空目录，核对文件名和字节摘要，再记录本次业务批号与通过的快照 ID。业务入口按这个 ID 恢复，不查 `latest`。若补齐后重跑，应再次核对，不能把原不完整快照改标为通过。

[可运行示例](verify.py)只用本机临时 Restic 仓库，输出通过的 ID 记在一份局部原子替换的文件。用于多进程发布时，另用数据库事务保护批号单调更新和原批次查证，并设置同快照的保留策略。只想做底层仓库完整性检查时可用 `check --read-data`，但它不判断业务回执是否齐全。

### 运行与验收

依赖 [Restic 0.20.0](https://github.com/restic/restic/releases/tag/v0.20.0)、Linux 或 macOS 普通用户及 Python 3.9+ 标准库。不要用 root：权限实验必须真正读不到文件。仓库根执行：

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

<a id="restore-overlay"></a>
### 月结重验时，旧回执会让缺件快照通过吗？

[发货对账](../../docs/scenarios/shipment-reconciliation-freshness.md#restore-overlay)中，同一批运费复核多次，即使固定了快照 ID，恢复目录也不能复用。默认覆盖恢复会留下本次快照没有的文件。若旧回执恰好就是清单期望的内容，核对文件名和两份摘要也发现不了缺件。

[验证脚本](verify.py)先恢复完整的 1345 分批次，再向同一目录恢复缺回执但备份退出码为 0 的版本。旧实现沿用相同标签的目录，新增断言在修复前报 `stale receipt masked missing file`。修复后 `promote` 为每次恢复创建私有空目录，在目录内核对清单，校验失败或恢复异常均不替换通过记录。保留旧工作目录中的文件，避免清理他人数据。

2026-12-24 在 macOS 26.5 arm64、CPython 3.13.7、Restic 0.20.0 本地仓库运行两次。普通用户从仓库根目录执行以下命令。实验中的输入和仓库随脚本退出清理。

```sh
TMPDIR=/tmp python3 -B labs/restic-freight-close-gate/verify.py "$(command -v restic)"
```

```text
overlay: incomplete snapshot plus stale receipt matches both expected hashes
isolated retry: rejected incomplete ID; complete replay kept the same approval
```

两次均保留完整快照的通过记录，重新提交完整版本仍得到相同记录。上表的拒读、缺件、补齐和旧版恢复也通过。此 Mac 上在文件同步目录测试时，读取受限扩展属性导致首次备份退出 3。上述命令只为本次合成数据指定本机临时位置。真实归档遇到退出 3 仍须阻止封账并排查读取错误。

[恢复示例](https://restic.readthedocs.io/en/stable/050_restore.html) · [恢复实现](https://raw.githubusercontent.com/restic/restic/v0.20.0/cmd/restic/cmd_restore.go) · [临时目录](https://docs.python.org/3/library/tempfile.html)
