# Bash：用 cmp 核对发货清单，别让进程替换吞掉导出失败

## 这个组件在项目中解决什么问题

定时对账把本次发货清单与独立封存的清单比较。导出程序写完两票后才发现无法确认本批完整性，退出 17；`cmp expected.csv <(producer)` 读到的字节完全一致，仍返回 0，即使 Bash 开启了 pipefail。预期是旧清单不变，只有导出命令和比对都成功才发布这批。

## 怎么使用

1. 准备 Bash、GNU diffutils、GNU coreutils。同一批两边使用固定的文本编码、行尾、列和顺序，`cmp` 只负责逐字节核对；将不同来源规范化、核查批号及上游是否封存留在上游。输入方能独立排序时先按业务键核对，不把字节排序本身当封账证据。
2. 导出任务不要用 `<(…)` 把有业务退出状态的命令塞进比对参数。`pipefail` 检查的是管道成员，不是进程替换的后台命令。用[发布脚本](publish.sh)把导出以前台命令写入同一目标目录下私有暂存文件，并显式判断退出状态。
3. 再执行 `cmp -s`：0 才继续，1 内容不一致，2 无法比对。最后在同一文件系统用 `mv -T` 替换当前版本。目标目录须由任务控制，本例单发布者，允许覆盖前一期；不是发布一次即不可变的下载。如果任务可能并发、强停或目标为对象存储，需要额外的版本裁决与恢复机制。文件相同也不能发现两侧来源共同漏单。

```sh
bash labs/bash-shipment-process-substitution/verify.sh
# 生产集成形式（前三项之后可带导出程序参数）：
# bash publish.sh current.csv approved-expected.csv trusted-exporter [args...]
```

**2026-12-20 实测**：Debian 13 x86_64 / Bash 5.2.37 / GNU cmp 3.10 / GNU mv 9.7，连续三轮通过。进程替换内容相同状态是 0，而生产程序预设返回 17；改前台检查后三个故障（生产失败、等量换单、参考文件不可读）返回 17、1、2，都保留旧一票，最终成功版本恰为 000042 和 000043 两票。未验证数据库、真实封账、并发发布、强杀或掉电持久性。

参考：[GNU Bash 手册：进程替换](https://www.gnu.org/software/bash/manual/html_node/Process-Substitution.html) · [GNU Bash：管道](https://www.gnu.org/software/bash/manual/html_node/Pipelines.html) · [GNU Bash 官方源码仓库](https://git.savannah.gnu.org/cgit/bash.git/) · [GNU cmp 手册及退出状态](https://www.gnu.org/s/diffutils/manual/diffutils.pdf#page=65)。
