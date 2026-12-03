# Hypothesis + unittest 验证发货库存状态

## 在项目中解决什么问题

库存服务收到预占、取消和确认发货操作时，同一个订单可能被重复提交，操作顺序也会变化。仅覆盖单个方法容易漏掉先预占再取消时多退库存一类问题。用 Hypothesis 生成一串库存操作，每完成一步就用独立的订单状态记录核对可用、预占和已发数量。

本实验用内存中的单 SKU 服务演示，同一个订单号只能成功预占一次。取消退回可用库存，发货把预占计入已发。订单结案后，重复操作不改库存。

## 怎么一起用

1. 在 Python 项目的测试依赖中加入 Hypothesis。用 [Stock](stock.py) 模拟业务入口，实际项目可以把同样的规则接到库存服务的测试适配层。
2. 在 [测试](test_stock.py) 用 `RuleBasedStateMachine` 和 `@rule` 让 Hypothesis 挑选操作顺序、订单号及数量。测试保留独立的订单状态，核对服务是否接受每次请求；小范围订单号会反复出现。
3. 用 `@invariant()` 在每步核对三个状态的件数与订单记录一致，可用库存非负，三类件数合计等于初始库存。把 `StockMachine.TestCase` 暴露给标准库 unittest，和普通测试一起执行。[Hypothesis 状态机](https://hypothesis.readthedocs.io/en/latest/stateful.html)

## 运行与验证

在已激活的 Python 3.11+ 虚拟环境，从仓库根目录执行。

```bash
python -m pip install -r labs/hypothesis-stock-state-machine/requirements.txt
python -B -m unittest discover -s labs/hypothesis-stock-state-machine -v
```

Python 3.13.7 和 Hypothesis 6.170.27 实测，普通库存测试和状态机测试均通过。状态机配置 120 个样例，每个样例最多 25 步。普通测试中，库存 5 件，先预占并取消 3 件，再为另一个订单预占并发货 3 件。最终可用 2、预占 0、已发 3，重复操作未改变结果。

在实验副本里把 `release()` 的 `self._available += units` 改成 `self._available += 2 * units`，重新执行。实测状态机将失败序列缩短到初始库存为 1，预占 1，再取消同一个订单。此时实际可用库存为 2，按订单状态应为 1。恢复原代码后两项测试重新通过。[重放失败样例](https://hypothesis.readthedocs.io/en/latest/tutorial/replaying-failures.html)
