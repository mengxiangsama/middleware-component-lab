# Python tomllib：TOML 里的 0.29 元应精确变成 29 分

**解决什么问题？** 优惠券门槛由 TOML 配置管理。Python 默认把 `0.29` 读成二进制浮点数，直接乘 100 再转 int，在此版本得到 28 分。线上校验会让差一分的订单也能用券。

**怎么使用？** 读取 TOML 时用 `parse_float=Decimal` 接住原始数字，再校验有限数值、金额范围和整分契约。把 `0.2900` 归一为 29 分；不要悄悄舍入 `0.291`，它不符合“两位有效小数”的配置接口。校验通过才替换运行中的阈值；失败保留上一个版本。

```toml
[coupon]
minimum = 0.29
```

```python
config = tomllib.loads(text, parse_float=Decimal)
# 校验 Decimal 精度、有限值和业务范围，再统一为整数分。
```

整数元和小数元都可按业务契约接受；布尔与字符串不要用宽松类型转换。TOML 支持写 `nan` 和 `inf`，金额字段必须明确拦截。也可以在配置中直接使用清晰的 `minimum_cents=29`，避免元和分混用。

## 最小实测

Python 3.12 标准库，无额外依赖，从仓库根运行：

```sh
python3 -B labs/tomllib-coupon-cent-config/verify.py
```

验证默认浮点路径为 28，精确路径为 29，实际判断拒绝 28、允许 29；整数与末尾零可用，7 份坏配置都不覆盖旧门槛。这里只测试内存配置和门槛，不访问优惠券服务、生产配置或支付流程。

[Python tomllib.parse_float](https://docs.python.org/3.12/library/tomllib.html) · [TOML 浮点数定义](https://toml.io/en/v1.0.0#float) · [CPython 解析测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_tomllib/test_data.py)
