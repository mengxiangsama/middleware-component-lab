# TypeSpec + OpenAPI 生成物流查询接口契约

物流网关和 Java 客户端在开发前需要约定运单查询的请求参数、正常响应和未找到时的错误体。用 TypeSpec 定义接口，OpenAPI emitter 将它编译为 OpenAPI 3.1。项目可以在提交时核对生成的契约，也可以把生成文件交给文档或客户端代码生成工具。[TypeSpec HTTP](https://typespec.io/docs/libraries/http/) · [OpenAPI 生成规则](https://typespec.io/docs/emitters/openapi3/openapi/)

| 组件 | 分工 |
| --- | --- |
| TypeSpec HTTP | 用声明式类型约定路径、查询参数、发货状态和错误响应。 |
| OpenAPI emitter | 将契约生成为 JSON，保留 `operationId`、参数位置、状态码和 JSON Schema。 |
| Node.js 校验脚本 | 读取真实编译输出，检查客户端所依赖的接口字段。 |

## 怎么接入

1. 在 [TypeSpec 源文件](main.tsp) 声明 `GET /shipments/{shipmentId}`。用 `@path` 指定必填运单号，用 `@query` 定义可选布尔参数 `includeEvents`。对运单号约定 `SHIP-` 加数字的格式。
2. 用类型联合声明正常响应与未找到响应。正常业务对象的 `status` 只接受 `PACKED`、`SHIPPED`，可以附带含 UTC 时间的轨迹列表，未找到响应用 `@statusCode` 标记 HTTP 404，JSON 体有错误码 `SHIPMENT_NOT_FOUND` 和消息。[OpenAPI 响应生成](https://typespec.io/docs/emitters/openapi3/openapi/#responses)
3. 在 [编译配置](tspconfig.yaml) 启用 `@typespec/openapi3`、指定 3.1.0 与 JSON 输出。服务端实现按同一约定处理业务。这里验证生成的契约，实际 HTTP 响应可用调用测试另行核对。

## 怎么运行和验证

准备 Node.js 22.19+（22 系列）或 24.11+，以及 npm，从仓库根目录执行。将实验复制到临时目录，按 [锁文件](package-lock.json) 安装依赖，运行实际编译器并检查 `tsp-output/openapi.json`。临时依赖、缓存与输出会随目录一起清理。

```sh
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r -- "$work_dir"' EXIT
    lab=labs/typespec-shipment-openapi
    for name in main.tsp tspconfig.yaml package.json package-lock.json verify.mjs; do
        cp "$lab/$name" "$work_dir/"
    done
    cd "$work_dir"
    export npm_config_cache="$work_dir/npm-cache"
    npm ci --ignore-scripts --no-audit --no-fund
    npm run verify
)
```

2026-12-03 在 macOS ARM64、Node.js 24.22.3、npm 10.9.2 和 TypeSpec 1.18.0 上实测。[校验代码](verify.mjs) · [TypeSpec 1.18.0](https://www.npmjs.com/package/@typespec/compiler/v/1.18.0)

| 项目 | 生成并核对的结果 |
| --- | --- |
| 规范与操作 | OpenAPI 3.1.0，操作 ID 为 `getShipment`。 |
| 参数 | 运单号来自路径且必填，有格式约束；`includeEvents` 是可选布尔查询参数。 |
| 响应 | HTTP 200 引用含状态枚举和可选轨迹列表的 `Shipment`；HTTP 404 引用含固定错误码的 `ShipmentNotFound`。 |
