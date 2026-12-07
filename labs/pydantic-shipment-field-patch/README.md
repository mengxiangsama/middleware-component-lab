# Pydantic 部分更新：显式关闭与清空，不能当成没传

**解决什么问题？** 调度端只修改运单的一项时，其他字段应该保留。空更新 `{}` 不能把“必须自提”重置为 `false` 或清除备注；主动传 `false` 或可空字段的 `null` 又必须生效。

**怎么使用？** 为更新请求定义只包含可修改字段的模型，严格校验 JSON 类型并拒绝未知字段。用 `model_dump(exclude_unset=True)` 得到经过校验且实际传入的字段，再更新已有记录。不要为了筛出补丁字段使用 `exclude_none` 或 `exclude_defaults`。

```python
patch = ShipmentUpdate.model_validate_json(request_body)
changes = patch.model_dump(exclude_unset=True)
# 只更新 changes 中出现的列。changes == {} 时业务上不变。
```

本例 `pickup_only` 只接受布尔值；备注允许清空，所以 `carrier_note` 可空。把 `null` 定义成“清空”仍是业务契约，不代表所有字段或接口应这样处理。模型不能替代实际的权限、版本冲突和数据库事务。

## 运行与核对

Python 3.12、Pydantic 2.13.4。如果环境还没有依赖，可从仓库根用一次性虚拟环境：

```sh
t=$(mktemp -d)
trap 'rm -rf -- "$t"' EXIT
python3 -m venv "$t/venv"
"$t/venv/bin/python" -m pip install --no-cache-dir 'pydantic==2.13.4'
"$t/venv/bin/python" -B labs/pydantic-shipment-field-patch/verify.py
```

| JSON | 必须自提（原来 true） | 备注（原有文字） |
| --- | --- | --- |
| `{}` | 保持 true | 保留 |
| `{"pickup_only":false}` | 改为 false | 保留 |
| `{"carrier_note":null}` | 保持 true | 清空 |
| 两字段均显式提供 | 改为 false | 清空 |

反例：普通 `model_dump()` 把两个默认值都写进去；`exclude_defaults` 吞掉显式 `false`，`exclude_none` 吞掉显式清空。脚本还核对 4 份坏请求以及运单 `000042` 始终是 7 件。仅验证本地模型和内存记录，未访问 API、数据库或真实运单。

[Pydantic 输出字段规则](https://docs.pydantic.dev/latest/concepts/serialization/#excluding-and-including-fields-based-on-their-value) · [上游测试](https://github.com/pydantic/pydantic/blob/v2.13.4/tests/test_edge_cases.py)
