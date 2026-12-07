# GNU Make 分组目标：同一批发货报表和清单一次生成

**解决什么问题？** 发货报表和校验清单由同一次导出生成。Make 若把它们当独立目标，请求两个文件时可能分别运行脚本；两个文件都在，但清单的批次版本和校验值不是那份报表的。

**怎么使用？** 用 GNU Make 的分组目标 `&:`，并保证一条 recipe 成功时真的生成全部输出。缺任一文件就重建整组。配套验证比较批次、行数、总件数和报表摘要；需要把同一组文件交给并发读者时，先写新版本的暂存路径，核对成功再更新发布指针。分组目标只协调构建，不承诺对读者原子发布。

```make
report.csv report.manifest.json &: input.csv generate.py
	python3 generate.py both
```

recipe 不用 `$@` 确定唯一要写的输出，因为它只是触发此次构建的目标名。依赖类型、路径和增加的新输出要和脚本对应。

## 最小实测

GNU Make 4.3+、Python 3.12，只在临时目录生成样例文件。从仓库根执行：

```sh
python3 -B labs/gnu-make-shipment-grouped-outputs/verify.py
```

| 用法 | 结果 |
| --- | --- |
| 独立目标 `:`，各自只生成当前目标 | 执行 2 次，报表版本 1、清单版本 2，摘要不符 |
| 分组目标 `&:`，并行请求两个输出 | 整组只生成 1 次，两份为同一批次 |
| 再次构建且没改输入 | 不增加运行次数 |
| 分别删除清单或删除报表 | 每次都生成新的一对，摘要相符，2 行 7 件 |

真实 GNU Make 与本地合成报表，无生产文件、发布指针或跨任务并发测试。命令失败导致半成品与后续重试另见 [GNU Make 失败产物](../gnu-make-shipment-failed-target/README.md)。[GNU Make 多目标规则](https://www.gnu.org/software/make/manual/html_node/Multiple-Targets.html) · [上游分组目标测试](https://github.com/mirror/make/blob/master/tests/scripts/features/grouped_targets)
