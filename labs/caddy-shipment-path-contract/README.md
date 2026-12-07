# Caddy：给发货接口加入口前缀，又不改后端路由

**解决什么问题：**统一入口暴露 `/shipping/shipments/000021?dock=east`，发货服务原有路由只有 `/shipments/000021`。若原样转发，后端兜底页也可能返回 200，网关探测看似通过却没有读到运单。预期只转发匹配的发货子路径，保留查询参数，并核对业务字段。

**怎么使用：**在 Caddyfile 用 `handle_path /shipping/*` 匹配并剥离前缀，接 `reverse_proxy` 指向发货服务。后端收到去掉前缀的路径及原查询。后端如果本身就注册了 `/shipping/...`，则用 `handle` 保留前缀。裸路径 `/shipping` 本例单独留给 404 兜底，如要重定向或服务首页应另配精确规则。

1. 从[官方发布](https://github.com/caddyserver/caddy/releases/tag/v2.11.9)准备 Caddy 2.11.9（核对对应平台文件哈希）和 Python 3.12。配置见 [Caddyfile](Caddyfile)，实验填入两个临时回环地址；管理端口和自动 HTTPS 关闭。
2. 仓库根执行 `python3 -B labs/caddy-shipment-path-contract/verify.py /absolute/path/to/caddy`。Python HTTP 服务负责返回合成回执并记录收到的路径；代理运行真实 Caddy。
3. 对照：`handle` 的 HTTP 200 是兜底；`handle_path` 同样是 200，但业务是东月台、单号 `000021`、件数 7。后端实际看到查询 `dock=east`；裸前缀与相邻 `/shipping-next/` 都返回 404，不到后端。

Debian 13 / Python 3.12.16 / Caddy 2.11.9，双进程仅环回 HTTP。不测试证书、真实上游、身份、生产探测、负载或跨站跳转。生产探测应对照版本、路由身份或一个已知业务字段，不只看 200。

[Caddy handle_path](https://caddyserver.com/docs/caddyfile/directives/handle_path) · [handle](https://caddyserver.com/docs/caddyfile/directives/handle) · [v2.11.9 URI 重写上游代码](https://github.com/caddyserver/caddy/blob/v2.11.9/modules/caddyhttp/rewrite/caddyfile.go)
