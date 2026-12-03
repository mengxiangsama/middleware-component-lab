# Go Task 编排仓库出入库报表的共享依赖

## 在项目中解决什么问题

报表 worker 要为同一份发货流水生成入库和出库两份汇总。两份报表可以同时计算，但都要等输入校验通过。对账清单需要等两份结果齐备。Go Task 用 `deps` 描述这些先后约束，并把这次执行共用的输入校验合并成一次。[Task 依赖说明](https://taskfile.dev/docs/guide/)

## 怎么接入

1. 在报表工作目录放置 [Taskfile.yml](Taskfile.yml)。让 `inbound` 和 `outbound` 都依赖 `validate-input`，并让 `assemble` 同时依赖两份汇总。Task 可以并行启动同层依赖，等它们都成功后才进入任务自己的 `cmds`。[Taskfile deps](https://taskfile.dev/docs/reference/schema/)
2. 在 `validate-input` 配置 `run: once`。这次 Task 调用中若两个分支都需要校验，后到的分支等待已开始的同一次校验。下一次调用 Task 会重新校验当天数据。[Taskfile run](https://taskfile.dev/docs/reference/schema/)
3. 从报表 worker 的工作目录执行 `task assemble`。调用方可检查 Task 的退出状态和清单。实验输出 `inbound.total`、`outbound.total` 和 `manifest.txt`。

## 怎么运行和验证

从 [Task v3.55.0](https://github.com/go-task/task/releases/tag/v3.55.0) 下载适合平台的发行包并核对发布页 SHA-256 文件。准备 Python 3，从仓库根目录运行。

```sh
python3 -B labs/taskfile-warehouse-reports/verify.py --task /absolute/path/to/task
```

[验证脚本](verify.py)在两个独立临时目录运行真实 Task CLI，分别写入合成的正常流水和含非法方向的流水，结束后清理文件。

| 输入 | 核对结果 |
| --- | --- |
| 有效流水 | 校验执行一次，入库汇总 10，出库汇总 4，清单同时包含这两个结果 |
| 流水第 3 行的方向无效 | 校验失败，命令退出失败，两份汇总及清单都没有生成 |

在 macOS ARM64、Python 3.13.7、Task 3.55.0 上实测通过。另取一份临时 Taskfile 去掉 `run: once` 做对照，发现同一次汇总实际运行了两次校验。
