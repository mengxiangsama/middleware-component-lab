# Python decimal：按单入账的佣金不要在月底重新取整

## 这个组件在项目中解决什么问题

示例合同按每笔成功付款的 1% 记奖励，每笔向下截到分。两笔各 1.99 元应各入 0.01 元，合计 0.02 元；月底先加原付款再取整就成了 0.03 元。另一个脚本改了 Decimal 的全局精度时，甚至会在取整之前把单笔结果舍错。

## 怎么使用

1. 从支付记录取得币种与实际成功金额，按约定接收两位小数的十进制文本，不从二进制浮点数恢复。示例只处理人民币、固定费率和非负金额；真实精度及舍入方式按业务合同。
2. 在本次计算的局部上下文内，精确乘费率，再按单调用 `quantize(Decimal("0.01"), rounding=ROUND_DOWN)`。固定精度应按输入上限推导；本例金额整数部分最多十位。
3. 期间报表汇总**已入账的分币**，不重算历史支付。例程的可选合同约定全额撤销冲回原已记金额，仅作算术对照，不决定你的退款规则。实际上线也要按付款事件去重、明确部分退款和账本审计。

```python
from verify import earned_credit

credit = earned_credit("1.99")  # 在示例目录导入
```

从仓库根目录运行，需 Python 3，无第三方依赖：

```sh
python3 -B labs/python-decimal-referral-credit/verify.py -v
```

实测 CPython 3.12.16 / Debian 13 x86_64：两笔各 0.01、账本 0.02；错误月汇总得到 0.03。外部精度设 2 时，直接乘积再量化会变 0.02/笔，局部上下文仍为 0.01。合成全额冲回一笔后余 0.01，超小数位、二进制浮点、负数及非有限金额不接受。没有实际支付、数据库或退款接入。

参考：[Python decimal API](https://docs.python.org/3.12/library/decimal.html#decimal.ROUND_DOWN) · [CPython 3.12 标准库](https://github.com/python/cpython/blob/3.12/Lib/decimal.py)

<a id="exact-credit-total"></a>
## 逐笔计提都对，为什么汇总和全额冲回仍会少几分？

[佣金结算选型](../../docs/scenarios/commission-settlement-replay.md#exact-credit-total)。即便每笔佣金已经正确截分，外层只有两位**有效数字**时，直接加总或用一元负号仍会舍入。比如 123.00 元与 1.99 元各按上例计提，账本中已有 1.23 和 0.01 元。正确合计是 1.24 元。若批准全额冲回第一笔，剩余应为 0.01 元。

从固定期间的已去重流水读取同一币种、同一账户口径的有符号金额。不要把结转的借贷两边混进计提总额。若已存整数分，直接按分求和。若读到两位小数的 Decimal，使用 [booked_total](verify.py) 将每笔精确换为整数分再累加。只在输出时还原两位小数。批准整笔冲回时，用原正向金额的 copy_negate()，不要按现行费率重算。已有负向流水只汇总一次。

```python
from decimal import Decimal
from verify import booked_total

original = Decimal("1.23")
entries = [original, Decimal("0.01"), original.copy_negate()]
assert booked_total(entries) == Decimal("0.01")
```

以上代码在实验目录运行。在仓库根目录执行[完整对照](verify_totals.py)：

```sh
python3 -B labs/python-decimal-referral-credit/verify_totals.py
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7。旧算法在精度 2 下误差可复现。新算法开启 Inexact 异常后跑两次，原三项测试也通过。

```text
unsafe sum=1.2 reversal=-1.2
booked=1.24 reversal=-1.23 net=0.01
1001 postings=100099999989.99 invalid rejected PASS
```

另验净负数、空集、抵消、换序及非法金额拒绝。遇到格式不符时中止报表，核对原流水后从同一快照重跑。函数不写库，也不识别重复事件。并发结转、退款资格与冲回去重须由账本处理，本轮只验证算术，未接财务系统。

[精度与加法示例](https://docs.python.org/3.13/library/decimal.html) · [无舍入取反](https://docs.python.org/3.13/library/decimal.html#decimal.Decimal.copy_negate) · [CPython 实现](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/_pydecimal.py)

<a id="credit-defaults"></a>

## 进程默认设置改变后，怎样让同一笔付款仍按原规则计提？

[佣金场景](../../docs/scenarios/commission-settlement-replay.md#credit-defaults)中，[计提函数](verify.py)原先仅用 `Context(prec=26)`。本机复现了两种失败。默认开启 Inexact 陷阱时，1.99 元按 1% 得 0.0199 元，截分抛 Inexact。默认 Emax 降至 2 并关闭异常陷阱时，100000.00 元的佣金变成 NaN。

现在每次调用都指定指数范围、舍入和异常策略，不改进程默认值。金额最多十位整数、两位小数，乘 0.01 后至多十二位有效数字、四位小数，精度 26 和指数范围 −26 到 26 足够。修改合同应重新推导。仅[独立回归脚本](verify_totals.py)临时改动 DefaultContext 并在 finally 恢复，勿在多线程服务里执行该测试。

2026-12-26 在 macOS 26.5 arm64、CPython 3.13.7 运行，无第三方依赖。在仓库根执行以下命令，首条应通过三项测试，第二条连续运行两次均包含下列输出。

```sh
python3 -B labs/python-decimal-referral-credit/verify.py
python3 -B labs/python-decimal-referral-credit/verify_totals.py
```

```text
isolated defaults: 1.99 -> 0.01; 100000.00 -> 1000.00
booked=1.24 reversal=-1.23 net=0.01
1001 postings=100099999989.99 invalid rejected PASS
```

仅验证本地计提、冲回算术和汇总，未测试真实入账、并发或补发。[上下文默认值](https://docs.python.org/3.13/library/decimal.html#decimal.Context) · [参考实现](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/_pydecimal.py) · [上游测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_decimal.py)
