# pandas 按注册批次区分首日消费和累计 LTV

## 这个组件在项目中解决什么问题

商城报表把注册用户和支付记录关联后，一位用户可能出现多行。若把关联后的行数当人数，或把后续日消费一起显示为「首日消费」，数字就会失真，即使关联本身没有重复。pandas 可明确核对关联基数、业务时区、观察窗和固定人数分母。

预期是 7 个注册成员的某批次，首日总消费 9 分，次日新增 198 分；累计到次日 207 分，不被当成首日消费。

## 怎么使用

1. 准备 Python 3.9+，在虚拟环境运行 `python -m pip install -r labs/pandas-cohort-day-window/requirements.txt`。注册源以会员 ID 唯一，消费源以成功支付事件 ID 唯一，金额用整数分，输入明确为 ISO 时间戳（带时区）。
2. [示例](cohort.py) 将 UTC 转成北京时间业务日，以注册日筛选队列，按会员关联支付，指定 `validate="many_to_one"`。排除注册时间之前的支付以及范围外的日期，而不是先把关联行数当人头。
3. 将 `day_index=0` 单独求和。累计指标用 0 到 n 日之和除以原注册人数，始终包含未付费会员。仅当数据源确认该日期已完整覆盖时才把无消费填 0；未观察完整显示为待统计。金额相等不代表重复，去重应核对业务事件 ID 而不是 `SUM(DISTINCT amount)`。

```sh
python3 -B -m unittest discover -s labs/pandas-cohort-day-window -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、pandas 2.2.3，合成数据与真实 pandas 运算。

| 指标 | 预期和实测 |
| --- | --- |
| 注册人数与首日消费 | 7 人，4+4+1=9 分 |
| LTV0 | 9/7，显示 1.29 分/人 |
| LTV1（包含首日） | (9+198)/7，显示 29.57 分/人 |
| 缺数据与重复键 | 完整无消费填 0，未完整拒绝出数；重复会员或事件 ID 则拒绝 |

验证跨 UTC 与上海午夜、注册前支付及观察窗外数据。未接生产数据库或 BI，不证明实际队列存在这些金额。退款、跨渠道支付合并和数据完整水位需按真实口径另行处理。

- [pandas merge 官方文档](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DataFrame.merge.html) · [时区转换](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DatetimeIndex.tz_convert.html) · [官方 merge 实现](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/reshape/merge.py)
