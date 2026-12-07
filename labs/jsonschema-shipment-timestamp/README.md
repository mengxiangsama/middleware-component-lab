# Python jsonschema：扫码回执必须带合法时区

**解决什么问题：**多仓扫描时间用于对账。没有时区的时间不能可靠换算，2 月 30 日不能按成功入库。Schema 写了 `format: date-time` 不等于 Python 在执行校验。即使传入 `FormatChecker()`，缺少相应的可选检查依赖也可能放过坏数据。

**怎么使用：**用带 RFC 3339 依赖的校验器，在应用启动时确认一条已知坏时间确实被拒。扫码事件进来后先执行 `iter_errors()`；有错误就返回字段路径，全部通过才提交给业务发布入口。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/jsonschema-shipment-timestamp/requirements.txt
.venv/bin/python -B labs/jsonschema-shipment-timestamp/verify.py
```

1. [契约](scan.schema.json)同时声明字段类型与 `format`；[脚本](verify.py)启动时检查 Schema 和坏时间，不把检查依赖缺失当成正常。
2. 带 `+08:00` 的时间及文本单号 `000021` 原样入列；缺时区、无效日期、错误偏移和数值类型均不入列。
3. 对照仅装 `jsonschema==4.26.0` 的干净虚拟环境：初始化会主动退出 2。用清单补齐 `rfc3339-validator==0.1.4` 后重跑，期望 `queue=1`。这对照假设环境确实未通过其他包安装该格式支持。

Debian 13 / Python 3.12.16 / jsonschema 4.26.0 实测。发布例程的接收端是进程内列表，不验证消息队列、去重或数据库。格式校验不是业务时间范围判断；是否允许迟到或未来扫码，另写规则。

[JSON Schema 2020-12 验证规范](https://json-schema.org/draft/2020-12/json-schema-validation#name-implementation-requirements) · [jsonschema 4.26.0 官方文档](https://python-jsonschema.readthedocs.io/en/v4.26.0/validate/#validating-formats) · [格式检查源码](https://github.com/python-jsonschema/jsonschema/blob/v4.26.0/jsonschema/_format.py)
