# Traefik 按路径分流发货与退货请求

发货和退货由两个应用处理时，可以对外提供同一个 HTTP 入口。调用方访问 `/fulfillment/shipments` 或 `/fulfillment/returns`，Traefik 把请求送到对应的服务。后端可以继续提供自己的 `/shipments` 或 `/returns` 路径。

| 组件 | 在项目里的用法 |
| --- | --- |
| Traefik HTTP Router | 根据路径选择发货或退货服务。精确路径用 `Path`，子路径用带尾部斜杠的 `PathPrefix`。 |
| `StripPrefix` 中间件 | 转发前移除 `/fulfillment`，并通过 `X-Forwarded-Prefix` 把此前缀传给后端。后端生成对外链接时可以使用这一前缀。 |
| 发货与退货应用 | 分别响应 `/shipments` 和 `/returns`，可以独立部署。本例用两个本机 Python HTTP 服务观察收到的请求。 |

## 接入步骤

1. 在 Traefik 静态配置里启用 HTTP 入口和 file provider，加载 [dynamic.toml](dynamic.toml)。
2. 发货路由使用 `Path` 精确匹配 `/fulfillment/shipments`，使用 `PathPrefix` 匹配 `/fulfillment/shipments/` 下的路径。尾部斜杠把匹配范围限制在这个路径段及其下级。给退货服务配置对应的路径。
3. 在两个路由上使用 `strip-fulfillment` 中间件，把对应服务的 `loadBalancer.servers` 配置为各自应用的内部地址。验证脚本会填入两个临时后端的端口。
4. 调用发货详情和退货详情，分别检查上游服务、实际路径以及 `X-Forwarded-Prefix`。查询参数随地址转发。

## 运行与验证

需要 Python 3 和 Traefik v3.8.0。示例实际使用 macOS ARM64 的官方发行文件。从仓库根目录运行以下命令，会校验发行包并在退出时清掉下载目录。其他平台可在发行页下载相应的 Traefik 二进制，校验后将可执行文件路径传入同一验证脚本。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  asset=traefik_v3.8.0_darwin_arm64.tar.gz
  release=https://github.com/traefik/traefik/releases/download/v3.8.0

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' 503742119bf499a8a7964b9f178bab3d6c5d5526ca7251b59fd469290b1c2744 "$asset" |
      shasum -a 256 -c
    tar -xzf "$asset" traefik
  )
  python3 labs/traefik-shipment-route/verify.py "$runtime_dir/traefik"
)
```

脚本启动一个 Traefik 实例和两个临时后端，三个监听地址都在本机回环接口上。发货后端记录两次请求，退货后端记录一次。三条未匹配路径均返回 HTTP `404`，两个后端的记录条数都没有增加。

```text
200 /fulfillment/shipments -> shipments /shipments; X-Forwarded-Prefix=/fulfillment
200 /fulfillment/shipments/101?include=carrier -> shipments /shipments/101?include=carrier; X-Forwarded-Prefix=/fulfillment
200 /fulfillment/returns/202 -> returns /returns/202; X-Forwarded-Prefix=/fulfillment
404 /fulfillment/shipments-archive
404 /fulfillment/returns-v2
404 /unknown
upstream requests: shipments=2, returns=1
```

## 官方资料

- [Traefik v3.8.0 发行文件](https://github.com/traefik/traefik/releases/tag/v3.8.0)
- [Traefik file provider](https://doc.traefik.io/traefik/reference/install-configuration/providers/others/file/)
- [Traefik HTTP 路由匹配规则](https://doc.traefik.io/traefik/reference/routing-configuration/http/routing/rules-and-priority/#path-pathprefix-and-pathregexp)
- [Traefik StripPrefix 中间件](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/stripprefix/)
