# Java Protobuf：二进制能转发未知字段，转成 JSON 后不一定

## 解决什么问题，怎么使用

发货事件新增 `hold_reason` 表示海关暂扣。中转服务仍用旧契约，只认识运单编号。若它接收后按 Protobuf 二进制原样透传或正确重编码，新的下游仍可能看到新字段；若把旧消息模型转成 JSON 再发，暂扣原因会丢失。升级服务前分别检查二进制与 ProtoJSON 通道，不用前者兼容就推断后者兼容。

准备 JDK 21、支持并行下载的 curl 和 Maven Central 网络。在仓库根目录运行：

```sh
sh labs/protobuf-json-forwarding/verify.sh
```

脚本用 `protobuf-java` 和 `protobuf-java-util` 4.33.2 的实际实现；用 DynamicMessage 构造两份描述符，不需要额外安装 protoc，不连接真实网关。

## 接入步骤

1. 锁定契约版本。这个运单事件两版共享类型名与编号 1，新版加编号 2 的字符串；不要复用已发布的字段编号。示例用十进制文本 `000123-1` 作为 ID，不转数字。
2. 如果中间服务要保留尚不理解的字段，优先不改变二进制表示或在更新时保留未知字段集合。旧模型收到新版二进制会把字段 2 放在 UnknownFieldSet；只逐字段重建旧对象或用 JSON 转码可能丢失它。
3. Java `JsonFormat.parser()` 默认拒绝旧契约不识别的字段名。显式 `ignoringUnknownFields` 可容忍请求，但不是无损转发；如果下游仍需要字段，要升级网关使用的新契约、用不解析载荷的透传路径，或另设计协议。先验证真实入口是否经过 JSON 和 DTO 映射。
4. 线级兼容与业务处置不同。即使中间服务能转发，依赖暂扣状态的旧业务逻辑是否能正常工作仍要另外验证。

## 如何核对

| 新版同一事件经过旧节点 | 新版下游看到编号 2 |
| --- | --- |
| 旧版本二进制解码再按二进制编码 | 仍为 CUSTOMS |
| 旧版 JSON 默认解析 | 明确拒绝未知字段 |
| 旧版 JSON 容许未知字段再转发 | 缺失，字符串读默认空值 |
| 旧版先收二进制，但把旧模型输出 JSON | 缺失，即使旧模型曾有 UnknownFieldSet |

只测实际 Java 编码、描述符及受控事件，不测试真实网关、消息持久化或跨语言性能。

[Proto3 未知字段](https://protobuf.dev/programming-guides/proto3/#unknown-fields) · [ProtoJSON 格式与演进](https://protobuf.dev/programming-guides/json/) · [Java Protobuf 4.33.2 源码](https://github.com/protocolbuffers/protobuf/tree/v33.2)
