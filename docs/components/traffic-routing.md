# 金丝雀与全链路灰度组件

以下用 `stable` 和 `canary` 标识两个版本。金丝雀可以按权重抽样，也可以按 Header 或 RPC 标签选定请求。验证时让两个版本在日志或测试响应中报告实际命中的版本。

## NGINX

### 按次收费的查价请求避免主备各收一笔

[一次授权与主备切换](../scenarios/quote-request-quota.md#proxy-attempt)对比一条访问中的两次尝试和两次独立授权。若备站接收也收费，在计费路径关闭透明切备，应用重试时再申请。[NGINX、HttpClient、Redisson 与 Valkey 联调](../../labs/redisson-shared-rate/README.md#proxy-attempt)

### 结算页放弃询价时停止两仓查询

[两仓运费与代理取消](../scenarios/carrier-quote-deadline.md#proxy-abort)对照客户端主动放弃、代理先超时和业务先到期。用[真实 NGINX、Node.js 和 Go 联调](../../labs/go-errgroup-warehouse-cancel/README.md#proxy-abort)检查代理如何处理断开，以及为何两种超时都能写出相同的 504 日志。若使用 Go 反向代理，见[三跳 HTTP/2 询价与 200 后断流](../scenarios/carrier-quote-deadline.md#http2-proxy)。

### 给只读库存查询设置有界的备用尝试

明确允许切换的上游失败及总尝试次数，主备都失败时保留错误。[实测：HTTP 503 回退和终止条件](../../labs/nginx-stock-read-fallback/README.md)。另见[只读库存切备](../scenarios/inventory-read-availability.md#read-backup)及 [Resilience4j 联调](../scenarios/inventory-read-availability.md#proxy-budget)，核对应用重发、慢主站、等待头和两端实收。备用已回 200 但正文慢时，另看[完整正文截止](../scenarios/inventory-read-availability.md#body-budget)。

NGINX 可按路径代理 HTTP 服务。通过 `location` 选择请求，再用 `proxy_pass` 指定上游。对 SSE 路径单独设置 `proxy_buffering off`，让上游逐条写出的事件经代理转递给浏览器。 [反向代理模块](https://nginx.org/en/docs/http/ngx_http_proxy_module.html) · [响应缓冲](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_buffering)

运行 [SSE 订单进度实验](../../labs/nginx-sse/README.md)，在两条事件之间暂停上游，先从代理读取首条事件，再放行上游并核对第二条事件和响应结束。

WebSocket 的 HTTP/1.1 握手需要转发 `Upgrade` 和 `Connection`。计划下线一个后端时，先将它标记为 `down`，校验配置后平滑重载。运行 [NGINX + Netty WebSocket](../../labs/nginx-netty-websocket/README.md)，核对握手响应、新连接路由和旧连接的回显。[WebSocket 代理](https://nginx.org/en/docs/http/websocket.html)

同一 SKU 的价格可能同时出现在单商品响应和批次推荐中。运行 [NGINX 推荐价快照缓存键](../../labs/nginx-recommendation-cache-generation/README.md)，核对旧请求晚到不覆盖新版本；版本由应用提供，缓存锁本身不保证数据最新。

商品目录等公开 GET 路由可用 `proxy_cache_lock` 减少同一缓存键同时回源；不能直接用于用户专属响应。[NGINX 缓存锁](../../labs/nginx-product-cache-lock/README.md)（含[等待超时后的回源与缓存](../../labs/nginx-product-cache-lock/README.md#lock-timeout)）以两种配置对照真实上游调用。若[商品新价已命中却又回旧价](../scenarios/box-list-price-view.md#public-cache-lock-age)，对照[锁龄到期、热重载与版本隔离实测](../../labs/nginx-product-cache-lock/README.md#lock-age)。当两次 HIT 来自不同网关时，先查[是否选了不同的公开价版本](../scenarios/box-list-price-view.md#public-cache-pool)，再看[双缓存预检、换版与回滚](../../labs/nginx-product-cache-lock/README.md#price-pool)。多个独立入口在同一组缓存上交替报新旧价，查[逐请求选版](../scenarios/box-list-price-view.md#public-cache-entries)及[选版源不可用时的处理](../../labs/nginx-product-cache-lock/README.md#shared-selection)。

若[预检后同版价格仍变化](../scenarios/box-list-price-view.md#public-cache-refill)，对照[直接填缓存与按批准原文核验](../../labs/nginx-product-cache-lock/README.md#checked-refill)。已经命中的错误副本不会触发回源检查。

### 重载后确认发货规则真正切换

配置检查与信号发出成功不等于 master 已经应用新监听。运行 [NGINX 发货入口重载验收](../../labs/nginx-shipment-reload-confirmation/README.md)，用真实监听冲突、错误日志和新 HTTP 连接对照新旧件数。

### 公开介绍可以陈旧，库存必须实时

仅公开介绍路由允许上游 503 时返回过期响应，库存路由保持错误而不是提供旧数量。运行 [NGINX 商品介绍与库存](../../labs/nginx-catalog-stale-stock/README.md)，核对 STALE、503 和上游恢复后的新数据。

#### 给公开介绍设置有限的回退宽限

响应头 `stale-if-error` 与代理指令不是可叠加的 503 回退限时器。运行 [NGINX 旧缓存宽限](../../labs/nginx-catalog-stale-deadline/README.md)，对比 1.28.0 在持续 503、启用指令和源站无响应头断开时的实际差异。


### 公开商品目录按响应编码复用

[公开商品 CSV 的压缩缓存](../scenarios/public-catalog-cache-encoding.md)：源站 gzip 与 identity 都声明 Vary，NGINX 代理暖缓存仍要分别核对编码和正文。紧急恢复下载见[绕读与停写](../scenarios/public-catalog-cache-encoding.md#emergency)。修复后仍串编码见[旧缓存切换](../scenarios/public-catalog-cache-encoding.md#rollout)。

## OpenSSL

[实测：整链有效期预警](../../labs/openssl-intermediate-expiry-window/README.md)：叶子的有效期未到不代表中间证书能覆盖业务窗口。

供应商批量上报可用独立签名和受信公钥在导入前检查原始字节。运行 [OpenSSL Ed25519 发货 CSV](../../labs/openssl-ed25519-shipment-csv/README.md)，核对换行、改件数、错公钥与签名截断。

HTTPS 入口共用地址时，分别核对 SNI 选择、证书主机名、信任链和有效期。运行 [OpenSSL 双证书入口](../../labs/openssl-sni-hostname-expiry/README.md) 对照默认和目标虚拟主机。

### 实际握手验证中间证书是否发送

服务器只发送叶子证书时，即便离线可用中间证书构建信任链，也可能无法握手。运行 [OpenSSL 中间证书](../../labs/openssl-label-gateway-chain/README.md) 核对业务结果。


[购物车跨库建单](../scenarios/cart-hold-quantity.md#inventory-service)使用双向 TLS 回查库存冻结。证书受信后再按服务身份决定能否查询。[订单与报表服务对照](../../labs/mysql-redis-cart-hold/README.md#inventory-service)。另验[库存端反向查单与停机恢复](../scenarios/cart-hold-quantity.md#service-recovery)，两个方向分别配置服务身份。

### 用 CRL 拦截退役设备的客户端证书

加载 CA 和 CRL 之外，还要在验证客户端的一端开启撤销检查。运行 [OpenSSL 扫码设备 mTLS](../../labs/openssl-scanner-client-revocation/README.md) 验证实际握手和业务字节。

### 离线核对服务端与设备端证书用途

同一受信链签出的叶子，仍要分开检查 `sslserver` 与 `sslclient`。[实测：发货网关和扫码设备的用途对照](../../labs/openssl-shipment-cert-purpose/README.md)。

## Caddy

给旧服务挂统一入口时运行 [发货路径合约](../../labs/caddy-shipment-path-contract/README.md)，对照 handle 保留前缀和 handle_path 剥离前缀，检查业务响应而非只看 HTTP 200。

Caddy 可以终止 TLS，并按路径把请求转发给 HTTP 上游。本地实验用 `tls internal` 生成证书，用 `handle` 和 `reverse_proxy` 匹配商品 API。客户端仅为本次连接加载实验 CA。上游使用 `X-Forwarded-Proto` 等字段识别原始请求时，应确认请求来自配置好的反向代理。[Caddy TLS](https://caddyserver.com/docs/caddyfile/directives/tls) · [反向代理](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

运行 [Caddy + Python HTTPS 商品 API](../../labs/caddy-tls-proxy/README.md)，核对默认客户端的证书拒绝、指定 CA 后的成功响应、转发字段与非匹配路径。

### 搭配 HTTP 就绪探针摘流与回切

用 `health_uri` 定时探测上游就绪状态，并在 `lb_policy first` 下优先选择配置中第一个可用上游。接入 Spring Boot 时，健康路径可以填启用后的 [Actuator readiness](release-tools.md#搭配-kubernetes-使用-http-探针)。运行 [Caddy + 双 HTTP 实例](../../labs/caddy-active-health/README.md)，观察首选实例的 readiness 返回 503 后被摘除，以及恢复 200 后请求回到首选实例。[主动健康检查](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#active-health-checks)

### 共享静态报表的预压缩版本

Caddy 会按请求选择已有旁挂压缩文件，不替你刷新它。运行 [Caddy 发货 CSV 预压缩](../../labs/caddy-shipment-precompressed/README.md)，对照两份响应的运单和件数、删除旧文件以及重建。

## Istio

在测试网格中准备同一个 Service 下的两个版本，给 Pod 分别标记 `version: stable` 和 `version: canary`。用 `DestinationRule` 将标签声明为同名的 subset，用 `VirtualService` 按请求选择 subset。下面是一跳的规则，将测试命名空间和 Service 名替换为实际值。Header 键使用小写，HTTP 路由从上到下选第一条命中的规则。可先用官方 Bookinfo 跑同类操作。[请求路由](https://istio.io/latest/docs/tasks/traffic-management/request-routing/) · [VirtualService](https://istio.io/latest/docs/reference/config/networking/virtual-service/) · [DestinationRule](https://istio.io/latest/docs/reference/config/networking/destination-rule/)

```yaml
apiVersion: networking.istio.io/v1
kind: DestinationRule
metadata:
  name: catalog
  namespace: demo
spec:
  host: catalog.demo.svc.cluster.local
  subsets:
    - name: stable
      labels: {version: stable}
    - name: canary
      labels: {version: canary}
---
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: catalog
  namespace: demo
spec:
  hosts: [catalog.demo.svc.cluster.local]
  http:
    - name: marked-canary
      match:
        - headers:
            x-release-track:
              exact: canary
      route:
        - destination:
            host: catalog.demo.svc.cluster.local
            subset: canary
    - name: default-stable
      route:
        - destination:
            host: catalog.demo.svc.cluster.local
            subset: stable
```

- 从网格内发起请求，带 `x-release-track: canary` 时命中 canary，未带或值不同则命中 stable。按比例测试可在同一条 route 中给两个 destination 设置权重。请求命中 canary 规则后，subset 缺少可用端点时不会因为下面还有 stable 规则而重新匹配。[权重切流](https://istio.io/latest/docs/tasks/traffic-management/traffic-shifting/) · [流量问题排查](https://istio.io/latest/docs/ops/common-problems/network-issues/)
- 第二跳的出站 HTTP 请求需要携带标记，第二个目标也需要已经生效的匹配规则。用实际代理的路由、集群和端点视图核对规则下发，另查目标版本的日志。回退测试时将匹配规则指向 stable 或移除灰度规则并保留显式 stable 路由，再重测两跳。[Istioctl 排查](https://istio.io/latest/docs/ops/diagnostic-tools/istioctl/)

## Apache Dubbo

Tag Router 按每次 RPC 的 `dubbo.tag` 从候选 Provider 地址中筛选实例。启动测试 Provider 时给灰度实例配置 `-Ddubbo.provider.tag=canary`，stable Provider 保持无标签。也可在支持相应规则版本的治理配置中下发动态 TagRule。动态规则以 Provider 应用为粒度，匹配的是 Dubbo 实例地址携带的属性，需确认客户端确实看到了规则及属性。[Tag Routing Rules](https://dubbo.apache.org/en/overview/what/core-features/traffic/tag-rule/) · [静态与动态标签](https://dubbo.apache.org/en/overview/what/core-features/traffic/introduction/)

- Dubbo 3 可在 Consumer 调用前用 `RpcContext.getClientAttachment().setAttachment("dubbo.tag", "canary")`。Provider 通过 `RpcContext.getServerAttachment()` 读取本次入站标签。需要继续调用下游时，在该次出站调用前设置 `ClientAttachment`，并核对实际标签。Dubbo 3 默认清理调用上下文，不自动将上游附件带入下一跳，可用 `PenetrateAttachmentSelector` 显式选出需透传的键。老版本的附件 API 和透传行为不同。[Dubbo 3 附件传递](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/framework/attachment/)
- 分别测试带标签、无标签和 canary Provider 下线。动态规则的 `force: true` 在标签子集为空时返回无 Provider 异常，`force: false` 可回退至无标签子集。停用动态规则前先确认是否仍有静态标签，并复测 Consumer 实际命中的版本。[TagRule 字段](https://dubbo.apache.org/en/overview/what/core-features/traffic/tag-rule/) · [流量隔离示例](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/traffic-management/isolation/)

### 用 Triple 直连运费服务

服务端用 Dubbo Triple 暴露 Java 运费接口，调用端通过 `tri://` 指定直连目标。运行 [Dubbo Triple 运费报价](../../labs/dubbo-triple-shipment-quote/README.md)，通过 IPv6 回环 RPC 对照不同仓库报价并核对服务端释放端口。[Dubbo Triple Java 接口](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/protocols/triple/interface/)

## Envoy

发货接口保留相同的请求路径时，可在 Envoy 设置两条有顺序的路由。第一条把可信入口标记的验收请求发给灰度版，第二条按权重分配普通请求。运行 [Envoy + HTTP 发货灰度](../../labs/envoy-shipment-canary/README.md)，用真实上游响应核对分流比例，并确认内部标记在选路后移除。[Envoy 路由配置](https://www.envoyproxy.io/docs/envoy/v1.40.2/api-v3/config/route/v3/route_components.proto)

## HAProxy

多个商户通过同一出口 IP 请求报价时，可以让 HAProxy 使用认证得到的商户 ID 作为 stick table 键，超限请求在代理层返回 `429`。运行 [HAProxy + HTTP 商户限流](../../labs/haproxy-merchant-rate/README.md)，核对共享 IP 的两个商户各有额度、外部同名头不会改变计数归属，以及统计窗口过后请求恢复。[HAProxy 流量限制](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/security/traffic-policing/)

若还需在出站时核对供应商总量与单店上限，参见[多入口报价限流](../scenarios/quote-request-quota.md)。任意连续 60 秒内分别给两家店留出机会，见[按店预留与重试](../scenarios/quote-request-quota.md#rolling-reserved)。

只读库存可让 HAProxy 依据应用的就绪状态切到备节点，拒绝把滞后状态当成一致库存。[备节点只读切换](../../labs/haproxy-stock-read-failover/README.md)对照主备可用、落后、接管和回切。

**按请求限制 HTTP 层重试**：运行 [HAProxy POST 与 GET 重试对照](../../labs/haproxy-http-retry-method/README.md)，真实转发比较写操作是否重复；业务端仍要幂等。

### 区分队列到期与后端等待

用前端返回码加源站收请求记录区分等待名额与后端响应超时。运行 [HAProxy 两阶段库存超时](../../labs/haproxy-inventory-queue-budget/README.md)，实测 503、504 与恢复。


## Traefik

发货和退货应用共用 HTTP 入口时，用 Traefik file provider 加载动态路由，并结合 `Path`、带斜杠的 `PathPrefix` 与 `StripPrefix`。运行 [Traefik + HTTP 发货退货分流](../../labs/traefik-shipment-route/README.md)，检查两个真实后端的收到路径、查询、原前缀头以及相似但未匹配的 URL。[Traefik 路由规则](https://doc.traefik.io/traefik/reference/routing-configuration/http/routing/rules-and-priority/) · [StripPrefix](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/stripprefix/)

## Spring Cloud Gateway

运行 [WebFlux Header 路由实验](../../labs/spring-cloud-gateway/README.md)，用两个本地 HTTP 上游验证精确匹配和 Header 转发，再停止灰度上游核对响应以及稳定版是否收到请求。

在 Server WebFlux 的路由里用 `Header` 谓词匹配入站请求。下面的两个本地端口应分别运行 canary 和 stable 测试服务，并能处理 `/catalog/**`。匹配灰度的路由顺序在通用路由之前。此 YAML 使用新版 WebFlux 前缀，4.2 参考文档使用 `spring.cloud.gateway.routes`，升级时按对应版本核对配置键。Header 的值使用 Java 正则表达式。[新版 Header 谓词](https://docs.spring.io/spring-cloud-gateway/reference/spring-cloud-gateway-server-webflux/request-predicates-factories.html) · [4.2 路由谓词](https://docs.spring.io/spring-cloud-gateway/reference/4.2/spring-cloud-gateway/request-predicates-factories.html)

```yaml
spring:
  cloud:
    gateway:
      server:
        webflux:
          routes:
            - id: catalog-canary
              uri: http://127.0.0.1:8082
              order: -1
              predicates:
                - Path=/catalog/**
                - Header=X-Release-Track, ^canary$
            - id: catalog-stable
              uri: http://127.0.0.1:8081
              order: 0
              predicates:
                - Path=/catalog/**
```

- 发同一路径的两次请求，分别带和不带 `X-Release-Track: canary`。在测试环境可用只读 `/actuator/gateway/routes` 查看路由 ID、匹配条件、顺序和 URI，再用应用日志确认实际命中的版本。若灰度服务不可达，Header 谓词本身没有失败回退能力。回退时从配置源撤下灰度路由并确认路由已经重新加载。[Actuator 路由查询](https://docs.spring.io/spring-cloud-gateway/reference/spring-cloud-gateway-server-webflux/actuator-api.html)
- Header 谓词只匹配 Gateway 收到的这一跳。核对第一跳收到的 Header，因为 `RemoveRequestHeader` 等过滤器可以移除它。继续向第二跳发起请求时，由该 HTTP 客户端明确携带标记，并核对第二跳的实际路由条件。[RemoveRequestHeader](https://docs.spring.io/spring-cloud-gateway/reference/spring-cloud-gateway-server-webflux/gatewayfilter-factories/removerequestheader-factory.html)

## 逐跳验证

1. 在测试环境对同一路径发带标记和不带标记两种请求。按同一个请求 ID 查看入口及连续两个 HTTP 或 RPC 跳，分别记录收到的标记、命中的规则和目标实例版本。
2. 让其中一跳漏传标记，再将灰度目标下线，最后应用回退配置。分别验证无标记请求、灰度目标缺失时的处理和回退后的实际路由。
3. 测试入口只接受可信来源设置的灰度标记。再发一条外部伪造标记的请求，核对它是否按入口规则被清除或忽略。HTTP Header 和 RPC 附件属于对应调用边界，进入消息或调度任务时检查实际消息或任务参数。
