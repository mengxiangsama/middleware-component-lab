# Python gRPC：关闭发货预览后停止下游运费查询

## 这个组件在项目中解决什么问题

管理台打开运单预览，通过预览服务向内部计价服务查询费用。若预览关闭、客户端取消或等待超时，中间服务不应另给下游完整的 5 秒预算，让上一页的查询继续占用资源。本例是只读查询，不讨论承运商创建运单成功与否。

## 怎么使用

1. 用 [freight.proto](freight.proto) 约定运单引用和整数分，构建时生成消息与两端 Stub。链路为管理台 → Preview.Quote → Rates.Lookup。客户端为整条链路指定 deadline。
2. Python 同步服务显式调用 `context.time_remaining()`。下游预算取剩余时间和本跳上限的较小值；已耗尽直接结束。如果客户端没有设 deadline，本例仍有 5 秒上限。
3. 用 `stub.Lookup.future(..., timeout=budget)` 获得可取消的下游调用，给入站 context 注册终止回调 `call.cancel`。注册返回 false 代表入站已结束，立即取消。只传截止时间不能处理提前关闭页面；处理方法也要让实际后端工作能停下来。
4. 本例在工作分段间查 `context.is_active()`。生产若等待数据库、HTTP 或队列，要传递相应的超时／取消信号；已经提交的写入不会因为 RPC 取消而回滚。超时和取消不是零运费，也不代表写操作没发生。

已有 Java gRPC 可先用[当前 Context 的自动传播示例](../grpc-deadline/README.md)；不要照搬 Python 代码。独立线程或其它客户端仍需确认该链路实际带着预算和取消信号。

## 运行与核对

Python 3.12 或 3.13 和 pip，从仓库根目录运行：

```sh
d=labs/grpc-python-freight-cancel
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/deps" "$work/stubs"
python3 -m pip install --no-cache-dir --only-binary=:all: --target "$work/deps" grpcio==1.76.0 grpcio-tools==1.76.0 protobuf==6.33.5
export PYTHONNOUSERSITE=1 PYTHONPATH="$work/deps:$work/stubs" TMPDIR="$work"
python3 -B -m grpc_tools.protoc -I "$d" --python_out="$work/stubs" --grpc_python_out="$work/stubs" "$d/freight.proto"
python3 -B "$d/verify.py"
```

2026-12-19 原版验证，Debian 13.7 x86_64、CPython 3.12.16、grpcio/grpcio-tools 1.76.0、protobuf 6.33.5，三次实测真实双跳回环 RPC。错误路径中外层超时后下游仍完成 ¥17.49 的查询；剩余预算与取消传播都接上后，超时或提前取消均未产出下游计算；普通请求仍得到 ¥17.49。

[运行代码和断言](verify.py)用门闩模拟可停止的计价计算，未连接真实计价后端、数据库、TLS、移动端协议或跨机网络。回环无 TLS 仅用于实验。

参考：[gRPC deadline](https://grpc.io/docs/guides/deadlines/) · [取消](https://grpc.io/docs/guides/cancellation/) · [Python 官方示例](https://github.com/grpc/grpc/tree/v1.76.0/examples/python/helloworld)。

<a id="preview-cents"></a>
## 计价成功却没传金额，怎样防止误显示包邮？

[发货预览](../../docs/scenarios/carrier-create-unknown.md#preview-cents)只接受非负整数分。旧版普通 proto3 int32 在未赋值时读出零，旧测试新增空应答后复现 `retry accepted as 0 cents`。保留[协议](freight.proto)字段号 1，改用 optional int32。按上方命令重新生成存根，并让计价端对免费报价也显式赋值。若使用旧生产端，零值可能在序列化时省略。先升级生产端及中转服务，确认端到端保留零值，再启用严格校验。无法确认时先显示不可用。需同时表达多种拒价原因时可另行设计 oneof，本例未验证。

在[预览服务](verify.py)的 Preview.Quote 中，取得下游结果后先检查 HasField("cents")，再判断负数。无效应答返回 DATA_LOSS，调用端停止展示本次价格并排查上游，不自动反复重试。修复后重查是只读操作。多次同时打开预览时，界面还需核对当前请求，防止旧响应覆盖新报价。

2026-12-28，macOS 26.5 arm64、Python 3.13.7、grpcio 与 grpcio-tools 1.76.0、protobuf 6.33.5。按上方命令生成存根，运行验证脚本三次均输出：

~~~text
missing=DATA_LOSS negative=DATA_LOSS free=0 retry=1749 replay=1749
~~~

真实双跳回环中，漏传与负一分都返回错误，显式零分保留字段。修正同一运单引用后连查两次均为 1749 分，原 deadline、主动取消和正常报价断言通过。测试使用固定计价输入，未接真实承运商、混合版本链路或页面。

[Protobuf 字段存在性](https://raw.githubusercontent.com/protocolbuffers/protobuf/main/docs/field_presence.md) · [gRPC 服务端示例](https://raw.githubusercontent.com/grpc/grpc/v1.76.0/examples/python/helloworld/greeter_server.py) · [Python HasField](https://raw.githubusercontent.com/protocolbuffers/protobuf/v33.5/python/google/protobuf/message.py)
