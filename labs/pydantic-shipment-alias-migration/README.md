# Pydantic：运单字段改名时，兼容旧名但拒绝两份不同的 ID

## 这个组件在项目中解决什么问题

承运商通知从 `shipment_id` 改用 `shipmentId`，一段时间会有两种生产者。有的消息在迁移期同时写两个字段。若字段给出两张不同的运单，消费者不能按优先级悄悄选一个，否则可能把状态记到错误运单。

## 怎么使用

1. 先确认两种字段名确实代表同一个业务字段。Pydantic 用 `AliasChoices` 接受任一旧名或新名，并保持字符串类型，不能把带零的运单号转成数字。
2. 在字段解析前检查双写：相同可接受，不同或类型不一致则拒绝。用 `extra="forbid"` 拦下未约定字段。仅声明别名不足以定义冲突的业务规则。
3. 对下游用 `model_dump_json(by_alias=True)` 输出唯一字段 `shipmentId`，能让后续按同一个标准 ID 关联或去重。此例验证的只是 JSON 契约，真正的状态转换、去重和消息发布仍需单独实现。

在仓库根目录运行，需 Python 3：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/pydantic-shipment-alias-migration/requirements.txt
.venv/bin/python -B labs/pydantic-shipment-alias-migration/verify.py
```

实测：旧字段、新字段和相等双写，输出都是 `shipmentId: "000123"`；双写但值冲突、数字运单号和未知字段均被拒绝。Debian 13 x86_64、CPython 3.12.16、Pydantic 2.13.4；没有连接真实承运商、消息中间件或仓储系统。

参考：[Pydantic 官方别名文档](https://docs.pydantic.dev/latest/concepts/alias/) · [Pydantic 官方序列化文档](https://docs.pydantic.dev/latest/concepts/serialization/) · [上游源码](https://github.com/pydantic/pydantic/tree/v2.13.4)
