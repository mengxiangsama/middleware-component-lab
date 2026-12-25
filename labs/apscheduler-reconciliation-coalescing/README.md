# APScheduler 合并或逐次补跑仓库对账任务

只覆盖当前库存快照时，可以合并迟到的计划。若每个历史班次都必须出账，先区分调度次数和业务回执。下方原实验只统计回调次数，四次执行也可能读了四次当前快照。要补齐停机期间的结果，见[按到期班表查缺](#shift-recovery)。

| 组件 | 在项目中的用法 |
| --- | --- |
| APScheduler | 根据触发器计算到期时间，用 `misfire_grace_time` 确定允许迟到多久，通过 `coalesce` 控制合并。 |
| 仓库对账函数 | 当前快照可以直接刷新。历史结果应根据独立班次和各班输入生成。 |
| 日志或作业记录 | 订阅 `EVENT_JOB_EXECUTED` 等事件，保存 `scheduled_run_time` 并核对补跑。 |

## 接入步骤

1. 安装 [APScheduler 3.11.3](requirements.txt)。用 `BackgroundScheduler` 注册对账函数，任务周期根据实际需求设置。
2. 设置 `misfire_grace_time` 覆盖可允许的补跑延迟。本例 600 秒内的到期计划都符合执行条件。只保留最新的补跑时设 `coalesce=True`；逐次处理则设 `coalesce=False`。
3. 在任务监听器记录实际完成的计划时间。这里用内存任务存储和暂停恢复复现积压。需要保留调度任务本身时考虑持久化任务存储。若重启后会重新注册轮询，则可单独保存业务班表和回执。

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

<a id="shift-recovery"></a>
## 对账服务停了两天，重启后怎样补齐每个仓的账？

**建议按业务班次查缺。** APScheduler 3.x 会按注册参数调用任务，完成事件里的计划时间不会自动传成业务参数。只统计调度次数，既不知道缺哪个班，也无法区分未交资料和真实零差异。单机 Python 作业可用 SQLite 存班表、冻结的两份票号集合和回执。已有 Quartz 与 MySQL 时可复用[按批准仓历补班](../../docs/scenarios/shipment-reconciliation-freshness.md#makeup-shift)。更多取舍见[场景](../../docs/scenarios/shipment-reconciliation-freshness.md#shift-recovery)。

### 最小接入

1. 在本地新库执行一次 [periods.py](periods.py) 中的 `DDL`。按独立批准的排班写入 `shift`，每个仓和班次使用全局唯一、永不复用的 ID，截止时间为 UTC 秒。停机前后都要有完整班表。本例不从回调次数推导班次。
2. 按班分别写入应发票号 `expected` 和实际扫描票号 `scanned`。票号在各自集合内唯一。只有两边都核准完整才置 `sealed=1`，此后冻结输入。全空也须明确封账。只有单边数据时保持未封，不能先报零。
3. 服务启动时重新注册 `scheduler.add_job(sweep, "interval", minutes=1, args=(db_path,), coalesce=True, max_instances=1)`。需要立即检查时启动时也调用一次 `sweep(db_path)`。传可持久保留的本机路径。间隔只决定何时查缺，不决定报告归属。若所有触发均超出宽限期，要等下次成功唤醒。
4. 每次 `BEGIN IMMEDIATE` 后再查已到期、已封账且没有回执的班次，分别数漏扫和多扫，整批提交。主键限制每班一行。写锁等待超时或写入失败时让调用方记录异常，排除故障后再扫。进程在提交后丢失响应也可以重扫。不要在事务里发送外部通知。

用下面的查询核对每班状态。绑定与本轮相同的截止秒。没有回执时差异数应为空，不能用最近一次成功的零覆盖。

```sql
SELECT s.id, s.sealed, r.missing, r.unexpected
FROM shift s LEFT JOIN receipt r ON r.shift_id = s.id
WHERE s.due_utc <= ?
ORDER BY s.due_utc, s.id;
```

### 复现与结果

在仓库根目录运行。Python 3.13 自带 SQLite，使用 [固定依赖](requirements.txt)。以下命令只清理本次创建的临时依赖目录。

```sh
(
  set -eu
  deps=$(mktemp -d)
  trap 'rm -rf -- "$deps"' EXIT
  python3 -m pip install --no-cache-dir --target "$deps" -r labs/apscheduler-reconciliation-coalescing/requirements.txt
  export PYTHONPATH="$deps"
  python3 -B labs/apscheduler-reconciliation-coalescing/verify_periods.py
  python3 -B -m unittest discover -s labs/apscheduler-reconciliation-coalescing -v
)
```

2026-12-24，macOS 26.5 arm64，Python 3.13.7。[验证脚本](verify_periods.py)用固定的 12 月 22 至 25 日班表模拟跨日积压，截止到 24 日北京时间 08:00。实际启动独立 Python 进程，每个新调度器将四个迟到的计划合并为一次，读取同一个临时 SQLite 文件。没有实际等待两天。

```text
APScheduler 3.11.3 SQLite 3.50.4
second insert failed: 0 receipts after rollback
one wake: 3 receipts; east-22 missing=1 unexpected=1; east-23 pending
two launches: 1 new receipt; restart: 0 new; total=4, future excluded
```

第二条回执写入时用数据库触发器引发失败，第一条也回滚。解除故障后，东仓 22 日应发 001、实扫 002，数量相同仍检出漏扫和多扫各 1。西仓 23 日完全匹配，东仓 24 日封账且两边均空，均为零。东仓 23 日未封账，补封后两个进程并行启动，合计只补一条漏扫 1 票的回执。再重启没有新增，25 日尚未到期。

只适合单机、小批量和冻结输入。未验证真实仓历缺失、封账后修订、锁超时、断电、大量积压、跨机或监控发布。错误班次需要另行审核更正，不能靠重扫覆盖。参考 [调度合并](https://apscheduler.readthedocs.io/en/3.x/userguide.html#missed-job-executions-and-coalescing)、[执行器源码](https://raw.githubusercontent.com/agronholm/apscheduler/3.11.3/src/apscheduler/executors/base.py)、[版本](https://pypi.org/pypi/APScheduler/3.11.3/json)、[事务](https://www.sqlite.org/lang_transaction.html)、[调度示例](https://raw.githubusercontent.com/agronholm/apscheduler/3.11.3/examples/schedulers/background.py)。

<a id="shift-review"></a>
## 西仓待复核时，东仓和北仓怎样先出账？

仅当各班结果可独立使用时，给[对账任务](../../docs/scenarios/shipment-reconciliation-freshness.md#shift-review)注册 [sweep_independent](periods.py)。同批必须同时成功时继续用 `sweep`。两个入口共用到期、封账和缺回执条件。分班模式不缩短外层写锁持有时间，适合单机小批量。

1. 用[原班表与安装命令](#shift-recovery)，在同一个设置了 PYTHONPATH 的子 shell 里运行 `python3 -B labs/apscheduler-reconciliation-coalescing/verify_review.py`。见[调度器与事件监听](verify_periods.py)及[完整输入和断言](verify_review.py)。
2. 示例用 SQLite 的 AFTER INSERT 触发器模拟业务复核。只有事务仍有效、错误码为 SQLITE_CONSTRAINT_TRIGGER 且消息严格等于 `shift under review` 时才隔离。FAIL 可能保留已写行，必须先回滚到该班保存点再释放。其他异常向外抛出，外层事务回滚。生产应由受控审批状态决定是否拒绝，不能把任意数据库异常当作待复核。
3. 返回值为本次新增班号和本次待复核班号。收到 EVENT_JOB_EXECUTED 后检查两份列表，再用上文 LEFT JOIN 查看未封账或缺回执的班次。事件丢失也可查库。未持久化复核原因，需到审批源核实。解除后按原班号重扫，已有回执不会重算。

2026-12-25，macOS 26.5 arm64、Python 3.13.7、APScheduler 3.11.3、SQLite 3.50.4。两次运行均得到以下输出。

```text
unknown failure: rollback all
scheduled: east missing=1, north matched, west held twice
released: west unexpected=1, replay=0, open and future excluded
```

先直接调用并注入北仓未知错误，确认没有回执。之后四次真实启动后台调度器，使用固定班次和截止时间。独立连接读到东仓漏扫一票、北仓零差异。西仓两次被拒均无回执，放行后只补西仓多扫一票，再跑无新增。未封账与未来班次始终无回执。未验证真实审批、跨机调度或通知。[SQLite 保存点](https://www.sqlite.org/lang_savepoint.html)
