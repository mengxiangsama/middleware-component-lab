# Pydantic 部分更新：显式关闭与清空，不能当成没传

**解决什么问题？** 调度端只修改运单的一项时，其他字段应该保留。空更新 `{}` 不能把“必须自提”重置为 `false` 或清除备注；主动传 `false` 或可空字段的 `null` 又必须生效。

**怎么使用？** 为更新请求定义只包含可修改字段的模型，严格校验 JSON 类型并拒绝未知字段。用 `model_dump(exclude_unset=True)` 得到经过校验且实际传入的字段，再更新已有记录。不要为了筛出补丁字段使用 `exclude_none` 或 `exclude_defaults`。

```python
patch = parse_patch(request_body)  # 见 verify.py，传入原始请求体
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

<a id="patch-keys"></a>
## 运单明细编辑时，同一字段出现两次怎么办？

[业务场景](../../docs/scenarios/shipment-header-pagination.md#patch-keys) · [完整脚本](verify.py)

把运单 000042 的自提开关依次传 true、false，并同时要求清空备注。直接调用本版模型的 JSON 解析会接受最后一个布尔值，严格类型校验无法判断操作人的真实意图。若接口禁止重复字段，在第一次解析原始请求时用 json.loads 的 object_pairs_hook 逐对检查解码后的键，再用 model_validate 校验类型，最后按上文提取变更。已经转成字典的请求只能在上游查重。

重复字段整次拒绝，提示调用方修正后重发，避免先清掉备注。相同赋值重放在没有其他写入时结果相同。并发写入建议另加版本条件，冲突后读回确认，避免旧请求覆盖新备注。未验证网关透传、并发写库、通知去重或实际承运商接口。

2026-12-26，macOS 26.5 arm64，按上面的命令使用 Python 3.13.7，两次运行结果一致。覆盖布尔正反序、转义后重名和同值重复，修正后只关自提。

```text
Python=3.13.7 Pydantic=2.13.4
missing fields preserve shipment; explicit false and explicit null apply
4 malformed patches rejected; shipment 000042 units=7 before/after
direct parse: last pickup_only=false; guarded: 4 duplicates rejected
corrected + replay: 000042 units=7 pickup_only=false note=leave at desk
```

[Pydantic 上游用例](https://raw.githubusercontent.com/pydantic/pydantic/v2.13.4/tests/test_edge_cases.py) · [序列化说明](https://raw.githubusercontent.com/pydantic/pydantic/v2.13.4/docs/concepts/serialization.md) · [Python JSON 解析文档](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/json.rst)
