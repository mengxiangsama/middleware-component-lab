# Dapr + HTTP 用 ETag 阻止库存状态被旧值覆盖

两个发货请求先后读到相同的可用库存，再各自计算扣减结果。先提交的扣减成功后，后一个请求需要识别手里的状态已过期。应用通过 Dapr State API 读取库存和 ETag，保存时带上原 ETag，让支持乐观并发的状态存储检查版本。[Dapr State API](https://docs.dapr.io/reference/api/state_api/#concurrency)

| 组件 | 分工 |
| --- | --- |
| 发货应用 | 读取数量和版本，计算扣减。收到冲突后重新读取，再判断预留条件。 |
| Dapr sidecar | 提供标准 HTTP 状态接口，把读写交给已配置的状态存储。 |
| `state.in-memory` | 在本次测试的 sidecar 内保存库存并核对 ETag。部署多个副本时，用支持 ETag 的共享存储并核对键前缀策略。[状态存储列表](https://docs.dapr.io/reference/components-reference/supported-state-stores/) |

## 怎么接入

1. 为仓库应用声明一个名为 `stock` 的 Dapr 状态组件。测试使用 [内存组件配置](components/stock.yaml)，要在 sidecar 重启后保留库存，需使用支持持久化的状态存储。[Dapr 内存状态存储](https://v1-19.docs.dapr.io/reference/components-reference/supported-state-stores/setup-inmemory/)
2. 请求 `GET /v1.0/state/stock/east-sku-101`，一起保留 JSON 中的可用量和 HTTP 响应头的 `ETag`。请求 `POST /v1.0/state/stock`，提交计算后的值、原 ETag 和 `first-write` 并发选项。[Dapr Save State](https://docs.dapr.io/reference/api/state_api/#save-state)

   ```json
   [
     {
       "key": "east-sku-101",
       "value": {"available": 7},
       "etag": "此前 GET 返回的 ETag",
       "options": {"concurrency": "first-write"}
     }
   ]
   ```

3. 写入返回 `204` 后读取可以看到新状态。返回 `409` 时重新读取并按新库存计算，成功后再推进订单。用同一个旧 ETag 重复提交仍会冲突。是否再试由服务的请求时限和库存规则决定。

## 怎么运行和验证

准备 Python 3 和 Dapr 1.19.3 的官方 `daprd`，macOS ARM64 发行包为 `daprd_darwin_arm64.tar.gz`，SHA-256 为 `98ad754f1e033e48012921d556bba1b8d531f8205f314df6ecfb616181a99339`。从仓库根目录运行，脚本在动态回环端口启动 sidecar，用 A/B 两个读取结果交错发出 HTTP 请求，结束时停止运行进程。[Dapr 1.19.3 发布包](https://github.com/dapr/dapr/releases/expanded_assets/v1.19.3) · [验证代码](verify.py)

```sh
python3 -B -u labs/dapr-state-etag/verify.py --binary /absolute/path/to/daprd
```

2026-12-03 在 macOS ARM64、Python 3.13.7、Dapr 1.19.3 上实测。

| 请求阶段 | 实测结果 |
| --- | --- |
| A、B 分别读取 | 都得到 10 件以及相同的 ETag。 |
| A 带原 ETag 扣 3 件 | HTTP 204，库存 7，ETag 更新。 |
| B 带旧 ETag 提交它先前算出的 8 件 | HTTP 409，重读仍为 7 件。 |
| B 重读后带新 ETag 扣 2 件 | HTTP 204，最终剩 5 件，ETag 再次更新。 |

将 B 的旧版本写入改为省略 ETag 的对照会收到 204，本实验的冲突检查按预期失败。
