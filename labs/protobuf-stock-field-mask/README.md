# Protocol Buffers：库存 PATCH 显式置零并整体替换仓库列表

**解决什么问题：**更新库存资料时，需要区分“未修改件数”和“把件数设成 0”。Proto3 非 optional 标量的默认零可能不出现在二进制正文。仓库列表又可能被默认合并追加，而 UI 想用新列表整体替换。

**怎么使用：**客户端传 FieldMask 明确哪些字段要改；服务端先同时校验字段存在和可修改白名单，再在副本上应用。只有 `units` 在 mask 才写数量；`warehouse_codes` 在 mask 时，用 `replace_repeated_field=True` 按业务约定替换。校验全部通过后再提交持久化。无 mask 请求本例拒绝，不会采用“更新所有字段”默认行为。

1. 在独立 Python 3.12 环境装依赖：`python -m pip install -r labs/protobuf-stock-field-mask/requirements.txt`。
2. 仓库根运行 `python3 -B labs/protobuf-stock-field-mask/verify.py`。脚本通过 Protobuf 运行时描述符动态创建一个小型 proto3 消息，不依赖 protoc。
3. 核对三个行为：mask 中的 units 从 7 变 0，即使默认值在正文未编码；默认合并把东、西仓都留着，替换模式只留西仓，明确空列表会清空；空 mask、未知字段、禁止改的 SKU 和负数都不改变旧值。

Debian 13 / Python 3.12.16 / protobuf 6.33.5。只验证运行时消息与合并，不测试 HTTP/gRPC 转发、ProtoJSON 字段名转换、服务存储或并发。对列表采用追加还是整体替换是 API 契约，客户端和服务端必须一致。

[Protobuf FieldMask 类型](https://protobuf.dev/reference/protobuf/google.protobuf/#fieldmask) · [上游 field_mask.proto](https://github.com/protocolbuffers/protobuf/blob/main/src/google/protobuf/field_mask.proto)
