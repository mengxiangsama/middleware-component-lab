# Python JSON：仓库没有请求时用 null，不让 NaN 使看板整页失效

**解决什么问题：** 统计任务遇到无请求的西仓，产出浮点 `NaN`；Python 的 `json.dumps` 默认能写下这个非标准标记，而前端按标准 JSON 解析时会拒绝整份报表。真正有请求却全部失败的东仓要显示 0%，不能和无请求同样显示。

**怎么使用：** 在业务计算时先核对 `0 ≤ 成功数 ≤ 请求数`。没有请求就写 `None`（JSON 的 `null`），有请求按正常比例计算。输出时显式设 `json.dumps(..., allow_nan=False)`，让非有限值报错；先生成完整序列化结果，再替换上一次已发布的文件。消费端可以用 `success_rate === null` 区分「暂无请求」与真实零成功率。

```sh
python3 -B labs/python-json-warehouse-nonfinite/verify.py
```

依赖 Python 3 和 Node.js，不用第三方包。Python 负责计算与序列化，Node.js 用实际的 `JSON.parse` 代表严格消费端。运行可核对：

- 旧报表含 `NaN` 或输入为任一非有限值：Node.js 拒绝旧格式，严格输出不替换上次结果。
- 修正后：东仓 0/2 → `0`，西仓 0/0 → `null`，南仓 3/4 → `0.75`，三个值均通过 Node.js 解析。

Linux CPython 3.12.16 和 Node.js 24.22.3 实测，单写者的合成临时报表。这里的 `null` 定义为采集正常且请求数是 0；若数据未到或采集异常，应另标状态，不能当成无请求。未验证并行发布、断电持久化、真实看板或 Prometheus 采集。

[Python JSON 非有限值](https://docs.python.org/3.12/library/json.html#infinite-and-nan-number-values) · [CPython 上游浮点测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_json/test_float.py) · [ECMAScript JSON.parse](https://tc39.es/ecma262/multipage/structured-data.html#sec-json.parse)
