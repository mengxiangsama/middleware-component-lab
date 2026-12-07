# GNU timeout：超时后子进程退出为 0，也不要发布半份报表

## 这个组件在项目中解决什么问题

导出任务写了 2 件后超过预算。收到 TERM 的子进程为了平稳退出返回 0，但没有写完报表。默认 GNU `timeout` 返回超时状态；用了 `--preserve-status` 则可能返回子进程的 0。若发布只看退出码，会把当前完整报表换成半成品。

## 怎么使用

1. 需要明确区分超时就使用默认状态行为，例如 `timeout --kill-after=5s 60s ./export.sh`，其 TERM 超时对照返回 124。只执行本轮独立子任务，设置合理预算和第二段终止上限。
2. 即使返回 0，也先校验独立暂存文件是否完整。本例要求只有正常完成才产生回执，再核对确切业务明细与件数；实际可用期望记录数、约束、校验和和批次 ID。回执里不要把正常取消写成成功。
3. 验证通过才用同目录临时文件替换正式结果；否则保留原版。若既有脚本必须保留子进程退出状态，尤其要做到这个发布门禁。

从仓库根目录运行，需 Linux、GNU coreutils / POSIX shell 与 Python 3：

```sh
python3 -B labs/gnu-timeout-shipment-publish-gate/verify.py
```

| 方案 | 真实退出状态和业务结果 |
| --- | --- |
| 默认超时 | 124；不发布，保留上一版 1 件 |
| preserve-status 只看状态 | 0；错误发布未完成的 2 件 |
| preserve-status 再验回执和明细 | 0；仍不发布，上一版为 1 件 |
| 正常完成 | 0；验证并发布 000021/2 与 000042/5，共 7 件 |

Debian 13 x86_64 / GNU coreutils 9.7 / CPython 3.12.16。只实测本机 GNU timeout、合成报表和会正常响应 TERM 的自建进程，不涵盖进程已脱离组、远程作业或所有超时状态。

参考：[GNU timeout](https://www.gnu.org/software/coreutils/timeout) · [GNU coreutils 9.7 实现](https://github.com/coreutils/coreutils/blob/v9.7/src/timeout.c)
