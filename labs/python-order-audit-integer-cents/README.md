# Python 订单对账：别让 Decimal 上下文吞掉一分钱

**解决什么问题？** 订单行账有 ¥10,000.00 和 ¥0.01，独立整单回执只有 ¥10,000.00。Python 用字符串建 Decimal 时金额是精确的，但如果同一执行上下文的精度只有 6，`sum()` 加法已经把 ¥0.01 舍掉，结果与回执假相符。预期是差 1 分并进入核对，而不是自动改线上账。

**怎么使用？** 人民币、来源都已经按各自合同定稿到分时，在对账入口先把金额文本校验为固定两位小数，再直接转整数分。所有行只做整数加法，减去独立回执得到差额。不要用乘 100 后强转整数来兜底舍入，也不要从浮点数恢复原账。

1. **依赖：** CPython 3.12，仅标准库。整单回执按真实订单和币种匹配独立账；输入应已核对分摊范围、行 ID 与更正版本。[已有行级核对](../../docs/scenarios/order-price-reconciliation.md#discount-audit)是另一环节，本例不判断漏行或重复行。
2. **输入：** [例程](verify.py)接受 1–9 位整数、2 位小数的 ASCII 文本；允许已记账的有符号调整，不从此例推断退款政策。空行集和空回执是资料不足，不能变成 0 元。Java/MySQL 场景可在适配层取精确 DECIMAL 文本，或直接统一用已验证的整数分；本例不改主库字段。
3. **结果：** 返回「行账减回执」的整数分。差额 0 只说明总额对齐，不证明每条分摊一致。保留来源、订单号、账本版本与差额，再做逐行核对。

```bash
python3 -B labs/python-order-audit-integer-cents/verify.py
PYTHONOPTIMIZE=1 python3 -B labs/python-order-audit-integer-cents/verify.py
```

2026-12-20，Linux x86_64 / CPython 3.12.16，正常和优化模式均通过。低精度 Decimal 合计使 ¥10,000.01 看成 ¥10,000.00；整数分保留 +1，回执改为 ¥10,000.01 后差额为 0。两种有符号大额抵消顺序结果相同。拒绝非两位、指数、超范围、非数字、浮点及资料缺失。仅合成算术实测，未联调 MySQL、支付、线上对账或接口输入。

依据：[Python 3.12 decimal 的运算上下文](https://docs.python.org/3.12/library/decimal.html) · [CPython Decimal 参考实现](https://github.com/python/cpython/blob/3.12/Lib/_pydecimal.py)。需要乘费率再按笔舍入时，参见[佣金单笔合同](../python-decimal-referral-credit/README.md)，不是本例的加减对账。
