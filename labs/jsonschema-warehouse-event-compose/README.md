# Python jsonschema：给共用发货契约加仓库字段

## 这个组件在项目中解决什么问题

承运商和仓库出库服务共用发货单号和运单号，但仓库事件必须再带 `warehouseCode`。如果复用的基础 Schema 写了 `additionalProperties: false`，那么用 `allOf` 加字段时，基础规则反而会拒绝合法的 `warehouseCode`。本例在组合后的外层拒绝未声明字段，保留合法扩展，同时拦下拼错的字段和丢了前导零的数值运单号。

## 怎么使用

1. 在[契约](warehouse-dispatched.schema.json)的 `$defs` 声明可复用部分（单号和运单号），不限制扩展字段。用 `allOf` 引用基础规则，并追加仓库的字段和必填要求。
2. 在最终发货事件的外层设 `unevaluatedProperties: false`。不要在基础对象显式写 `additionalProperties: true` 来代替省略，它会把匹配不到的字段也算作已评估，削弱外层拦截。若内层另有对象，需要分别约束内层。
3. 用 `Draft202012Validator.check_schema` 在启动时检查契约。生产者序列化 → `iter_errors` 验证 → 没有错误才交给发布接口；有错误记录路径和关键字，并按业务规则隔离。实验的发布端只是内存回调，不连接消息队列。

从仓库根目录运行。没有现成依赖时，在虚拟环境安装：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/jsonschema-warehouse-event-compose/requirements.txt
.venv/bin/python -B labs/jsonschema-warehouse-event-compose/verify.py
```

| 输入 | 预期 |
| --- | --- |
| 合法仓库事件，旧基础规则限制额外字段 | 误拒绝 `warehouseCode` |
| 同一事件，组合后再严格校验 | 发布一次；运单号原样为字符串 `000423` |
| 额外拼错的字段，或缺少仓库编号 | 拒绝，不发布 |
| 仓库编号格式错，或运单号被改成数字 | 拒绝，不发布 |

实测：Debian 13 x86_64、CPython 3.12.16、jsonschema 4.26.0。此例验证契约及发布门禁，不验证消息投递、去重或真实仓库编号。严格契约下消费者可能拒绝生产者新增字段，应先验证消费者兼容性再发布。已有的 [NetworkNT 配送地址教程](../json-schema-order-validation/README.md)使用的是单一对象加条件字段，而不是复用和组合基础契约。

参考：[JSON Schema 对象组合示例](https://json-schema.org/understanding-json-schema/reference/object#unevaluated-properties) · [jsonschema 4.26.0 官方文档](https://python-jsonschema.readthedocs.io/en/v4.26.0/validate/) · [官方实现](https://github.com/python-jsonschema/jsonschema)
