# Fastify 按 Schema 校验运单参数和输出字段

用户端查询运单时，只需要运单号和状态。应用内部的查询结果还可能包含成本等后台字段。Fastify 在同一路由上可以先验证路径参数，再按响应状态选择对应的 JSON Schema 序列化对象。[Fastify 校验与序列化](https://fastify.dev/docs/latest/Reference/Validation-and-Serialization/)

| 组件 | 分工 |
| --- | --- |
| Fastify 路由 | 定义 `GET /shipments/:shipmentId` 和各状态的响应模型。 |
| Ajv | 在 handler 查询业务数据前校验 `shipmentId` 的格式。 |
| fast-json-stringify | 按响应 Schema 输出公开字段。 |

## 怎么接入

1. 配置 `schema.params`，要求 `shipmentId` 符合 `SHIP-` 加数字的约定。不合格式的请求由 Fastify 返回 400。
2. 在 `schema.response[200]` 中列出公开的运单号与状态，声明必填字段，并设置 `additionalProperties: false`。在 `schema.response[404]` 中定义未知单号的错误码。
3. 在业务 handler 中查询运单，返回结果对象或指定状态的错误体。响应 Schema 控制发送的字段，访问权限仍由应用自己的认证与授权处理。[Fastify 输出 Schema](https://fastify.dev/docs/latest/Reference/Validation-and-Serialization/#serialization)

## 怎么运行和验证

准备 Node.js 22+ 与 npm。从仓库根目录运行。脚本在随机回环端口启动 Fastify，再用真实 HTTP 请求验证状态和 JSON。

```sh
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r -- "$work_dir"' EXIT
    lab=labs/fastify-shipment-response-schema
    for name in package.json package-lock.json verify.mjs; do
        cp "$lab/$name" "$work_dir/"
    done
    cd "$work_dir"
    export npm_config_cache="$work_dir/npm-cache"
    npm ci --ignore-scripts --no-audit --no-fund
    npm run verify
)
```

2026-12-03 在 macOS ARM64、Node.js 24.22.3、Fastify 5.12.8 上实测。[验证代码](verify.mjs) · [Fastify 5.12.8](https://www.npmjs.com/package/fastify/v/5.12.8)

| 请求 | 实测结果 |
| --- | --- |
| 合法且存在的 `SHIP-101` | 200，输出只有 `shipmentId` 与 `status`。 |
| 格式错误的 `invalid-id` | 400，查询处理器没有执行。 |
| 合法但不存在的 `SHIP-404` | 404，输出 `SHIPMENT_NOT_FOUND`。 |

去掉 200 的响应 Schema 后，合成数据中的 `internalCostFen` 也随对象输出，精确比较响应字段的断言按预期失败。
