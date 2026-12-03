# Envoy + HTTP 发货服务的加权灰度

## 在项目中解决什么问题

发货服务上线时，稳定版和灰度版共同提供 `/shipments/101`。平台团队希望常规请求约 80% 进入稳定版、20% 进入灰度版，同时让内部验收人员稳定访问灰度版。Envoy 根据路径和验收标记选路，两个 HTTP 上游保持同一业务接口。[HTTP 路由架构](https://www.envoyproxy.io/docs/envoy/v1.40.2/intro/arch_overview/http/http_routing)

## 两个组件怎么一起用

1. 把稳定版、灰度版分别配置为 `stable` 和 `canary` cluster。在项目中用实际服务发现地址替换示例 Docker 别名，两个版本都提供发货查询接口。[Envoy Cluster 配置](https://www.envoyproxy.io/docs/envoy/v1.40.2/api-v3/config/cluster/v3/cluster.proto)
2. 在 [Envoy 配置](envoy.yaml) 中把验收路由放在前面。该路由同时匹配 `/shipments/101` 和 `x-release-cohort` 精确值 `qa`，总是发给 `canary`。后一条只匹配同一路径，用 `weighted_clusters` 设置稳定版 80、灰度版 20。Envoy 采用第一条匹配的路由，加权结果是请求级分布。[路由与权重字段](https://www.envoyproxy.io/docs/envoy/v1.40.2/api-v3/config/route/v3/route_components.proto)
3. 生产公网入口先移除客户端传入的同名标记。可信入口验证身份、判定验收名单后写入 `qa`，再转发给仅供可信入口访问的 Envoy 监听器。Envoy 在选路后通过 `request_headers_to_remove` 删除该内部标记，发货服务继续按自己的业务规则访问数据。实验通过回环端口模拟可信入口注入。[Envoy VirtualHost](https://www.envoyproxy.io/docs/envoy/v1.40.2/api-v3/config/route/v3/route_components.proto#config-route-v3-virtualhost)

## 怎么运行和验证

准备 Docker 和 Python 3，从仓库根目录运行以下命令。脚本用固定摘要的镜像启动一个 Envoy 和两个临时 [HTTP 服务](upstream.py)。只有 Envoy 的端口发布到 `127.0.0.1`，三个容器和独立 Docker 网络在结束时清理。[Envoy v1.40.2](https://github.com/envoyproxy/envoy/releases/tag/v1.40.2) · [Envoy 官方镜像](https://hub.docker.com/r/envoyproxy/envoy) · [Python 官方镜像](https://hub.docker.com/_/python)

```sh
python3 -B -u labs/envoy-shipment-canary/verify.py
```

脚本核对每个成功请求的业务字段和回传请求 ID，再按实际返回的上游版本计数。每个成功请求还要通过上游对内部标记是否存在的检查。

2026-12-03 在 macOS 26.5 ARM64、Docker Engine 27.3.1 上完成两次独立运行。代理使用 Envoy 1.40.2，两个 HTTP 上游使用 Python 3.15.2。

| 请求 | 实测结果 |
| --- | --- |
| 标记精确为 `qa` 的 16 次请求 | 均进入灰度版，灰度上游没有收到内部标记。 |
| 标记为 `qa-preview` 的 16 次请求 | 两次运行分别得到稳定版 11、灰度版 5 和稳定版 15、灰度版 1。两个上游均未收到标记。 |
| 无标记的 800 次请求 | 第一次稳定版 624、灰度版 176，第二次稳定版 631、灰度版 169。两次灰度版样本数均在 100 到 220 的容差内。 |
| 另一个路径带 `qa` 标记 | Envoy 返回 HTTP 404。 |

样本次数和容差用于发现路由规则失效。实际灰度比例应通过业务流量窗口中的按版本监控核对。
