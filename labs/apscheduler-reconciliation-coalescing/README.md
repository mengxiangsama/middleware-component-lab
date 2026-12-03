# APScheduler 合并或逐次补跑仓库对账任务

Python 仓库对账进程可能临时暂停，恢复时已有多次运行到期。只覆盖当前库存快照的任务可以合并过期计划，只补一次。需要按每个历史周期输出报表时，可以让各到期时间依次执行。

| 组件 | 在项目中的用法 |
| --- | --- |
| APScheduler | 根据触发器计算到期时间，用 `misfire_grace_time` 确定允许迟到多久，通过 `coalesce` 控制合并。 |
| 仓库对账函数 | 根据业务定义选择生成当前快照或保留每次周期的结果。 |
| 日志或作业记录 | 订阅 `EVENT_JOB_EXECUTED` 等事件，保存 `scheduled_run_time` 并核对补跑。 |

## 接入步骤

1. 安装 [APScheduler 3.11.3](requirements.txt)。用 `BackgroundScheduler` 注册对账函数，任务周期根据实际需求设置。
2. 设置 `misfire_grace_time` 覆盖可允许的补跑延迟。本例 600 秒内的到期计划都符合执行条件。只保留最新的补跑时设 `coalesce=True`；逐次处理则设 `coalesce=False`。
3. 在任务监听器记录实际完成的计划时间。跨进程重启需要持久任务存储，本例使用内存任务存储和暂停恢复来复现积压。

## 运行与验证

在仓库根目录启动，实测为 Python 3.13。

```sh
cd labs/apscheduler-reconciliation-coalescing
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest -v test_reconciliation_schedule
```

[测试](test_reconciliation_schedule.py) 使用真实后台调度器，以一条已落后四次运行的间隔任务模拟暂停后积压。监听器核对计划时间，结束后关闭调度器并等待执行线程回收。

| 配置 | 实际完成次数 | 计划时间 |
| --- | ---: | --- |
| `coalesce=True` | 1 | 四个到期时间中最新一次 |
| `coalesce=False` | 4 | 按原先计划时间顺序依次完成 |

## 官方资料

- [APScheduler 迟到运行和合并](https://apscheduler.readthedocs.io/en/3.x/userguide.html#missed-job-executions-and-coalescing)
- [APScheduler 3.11.3](https://pypi.org/project/APScheduler/3.11.3/)
