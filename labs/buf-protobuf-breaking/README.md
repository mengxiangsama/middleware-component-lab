# Buf CLI + Protocol Buffers 检查订单事件兼容性

## 在项目中解决什么问题

发货服务要扩展已经发布的 `OrderCreated` 事件。在消费者滚动升级期间，旧版代码仍会读取事件。用 Buf 在提交或发布流水线里比较候选 `.proto` 和已发布协议，让兼容性问题在部署前暴露。

## 怎么使用

1. 安装 Buf CLI 1.75.0，在项目里添加 `buf.yaml`。用 `buf lint` 检查协议文件规范，用 `buf build` 编译 Schema。[安装](https://buf.build/docs/cli/installation/) · [本例 FILE 配置](buf.yaml)
2. 保留已发布版本作为比较基线。项目中可在发布时用 `buf build -o released.binpb` 保存二进制描述符，再在候选版本的工作区运行 `buf breaking --against /path/to/released.binpb`。[命令说明](https://buf.build/docs/reference/cli/buf/breaking/) · [订单事件基线](fixtures/baseline/order/v1/order_created.proto)
3. 根据需要使用 `FILE` 或 `WIRE`。本例把 FILE 用在还要保持字段名和生成代码接口的协议，把 WIRE 用在专门核对 Protobuf 二进制的场景。[本例 WIRE 配置](wire.yaml) · [Breaking 规则类别](https://buf.build/docs/breaking/rules/)

## 怎么运行和验证

准备 Python 3，在仓库根目录运行。[验证脚本](verify.py) 为每份协议创建独立工作区，编译后逐个比较，并核对拒绝时的退出码与规则 ID。

```sh
python3 labs/buf-protobuf-breaking/verify.py --buf /path/to/buf
```

| 候选协议 | FILE | WIRE |
| --- | --- | --- |
| 增加 `optional string trace_id = 3` | 通过 | 通过 |
| tag 1 的 `order_id` 从 `string` 改为 `uint64` | 拒绝，`FIELD_SAME_TYPE` | 拒绝，`FIELD_WIRE_COMPATIBLE_TYPE` |
| 同 tag、同类型，把 `order_id` 改名为 `id` | 拒绝，字段名及 JSON 名称变化 | 通过，二进制的 tag 和类型保持一致 |

2026-12-01 在 macOS 26.5 ARM64 使用官方 Buf 1.75.0 实测，四份协议的 lint 和 build 都成功。三种变更的兼容性结果符合表格，脚本核对了拒绝用例的退出码 `100`。

## 官方资料

- [Buf 1.75.0 发行记录](https://github.com/bufbuild/buf/releases/tag/v1.75.0)
- [Buf 向后兼容教程](https://buf.build/docs/breaking/)
