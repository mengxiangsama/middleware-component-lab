# Pydantic：运单字段改名时，兼容旧名但拒绝两份不同的 ID

## 这个组件在项目中解决什么问题

承运商通知从 `shipment_id` 改用 `shipmentId`，一段时间会有两种生产者。有的消息在迁移期同时写两个字段。若字段给出两张不同的运单，消费者不能按优先级悄悄选一个，否则可能把状态记到错误运单。

## 怎么使用

在[回执接收入口](../../docs/scenarios/shipment-scan-admission.md#carrier-alias)先把原始 UTF-8 字节或字符串交给 [canonical](verify.py)。不要先转字典。Python 解码时通过 object_pairs_hook 检查每个对象，解码后同名即拒绝，值相同也不放行。再把无重名对象交给 Notice.model_validate。

1. 先确认两种字段名确实代表同一个业务字段。Pydantic 用 `AliasChoices` 接受任一旧名或新名，并保持字符串类型，不能把带零的运单号转成数字。
2. 在字段解析前检查双写：相同可接受，不同或类型不一致则拒绝。用 `extra="forbid"` 拦下未约定字段。仅声明别名不足以定义冲突的业务规则。
3. 对下游用 `model_dump(mode="json", by_alias=True)` 输出统一的运单字段 `shipmentId` 和原 status。用运单号关联，不用它单独去重，同一运单可以有多个状态事件。此例验证的只是 JSON 契约，真正的状态转换、去重和消息发布仍需单独实现。

在仓库根目录运行，需 Python 3：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/pydantic-shipment-alias-migration/requirements.txt
.venv/bin/python -B labs/pydantic-shipment-alias-migration/verify.py
```

2026-12-04 实测，旧字段、新字段和相等双写，输出都是 `shipmentId: "000123"`；双写但值冲突、数字运单号和未知字段均被拒绝。Debian 13 x86_64、CPython 3.12.16、Pydantic 2.13.4；没有连接真实承运商、消息中间件或仓储系统。

参考：[Pydantic 官方别名文档](https://docs.pydantic.dev/latest/concepts/alias/) · [Pydantic 官方序列化文档](https://docs.pydantic.dev/latest/concepts/serialization/) · [上游源码](https://github.com/pydantic/pydantic/tree/v2.13.4)

## 同名覆盖如何复现和恢复

以这条合成通知为例，旧入口先把第二个 shipmentId 覆盖到第一个上，随后两种别名恰好相同，错误通过。

```json
{"shipment_id":"000123","shipmentId":"000124","shipmentId":"000123","status":"ACCEPTED"}
```

按上方命令运行。2026-12-28，macOS 26.5 arm64、CPython 3.13.7、Pydantic 2.13.4、pydantic-core 2.46.4。旧入口返回 000123，新入口抛 DuplicateField。两次均为 `Ran 4 tests`、`OK`。还覆盖同值重复、转义后重名、重复状态、两种别名冲突、非法 UTF-8、残缺 JSON、拒绝字典和修正后保留前导零。

接收服务应在状态写入之前处理异常。DuplicateField、解码错误和 ValidationError 转入坏数据处理，要求来源修正后重新提交，原样重试不会消除歧义。TypeError 提示检查接入层是否提前转成了对象。若原始载荷已经丢失，请来源重发。并发投递另需来源与事件号、持久去重和状态转换条件。本例只检查字段与归一化，不验证状态枚举、承运商网络或落库。

参考 [Python 解码钩子](https://docs.python.org/3.13/library/json.html) · [Pydantic 2.13.4 别名测试](https://raw.githubusercontent.com/pydantic/pydantic/v2.13.4/tests/test_aliases.py)。
