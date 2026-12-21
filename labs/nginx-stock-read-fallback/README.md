# NGINX：读库存时只允许一次备用查询，两边失败就如实返回

**解决什么问题：** 商品页读取库存，主读实例维护时可能返回 503。如果备用读实例仍可提供符合业务新鲜度的库存，希望查询继续；主备都不可用时应返回错误，不能把失败包装成库存 0 或成功。

**怎么使用：** 为只读库存路径使用独立 upstream，配置同源数据的备用读实例。这段配置只限定允许尝试的失败类型和总次数；新鲜度、一致性及端到端时限另行设计。

```nginx
location = /stock {
    proxy_pass http://stock_origins;
    proxy_next_upstream error timeout http_503;
    proxy_next_upstream_tries 2;
}
```

- 2 指总尝试次数，含第一次请求。本例只验证备用 GET，不能照搬给创建订单、支付或库存写入。
- HTTP 503 是否切换由上面策略显式控制；客户端收到响应后，不假定还可重试另一上游。
- 在日志记录 `$upstream_status` 便于看出「503 后 200」，不要只看最终成功。示例用 `X-Lab-Attempts` 在回环测试暴露结果，不要求在生产返回该响应头。为简明，样例使用 `max_fails=0` 禁用被动摘除，不是生产配置建议。

```sh
sh labs/nginx-stock-read-fallback/verify.sh
```

依赖 Linux、C 编译器、make、curl、tar、GnuPG 和 Python 3。脚本验证 nginx.org 发布签名，编译 NGINX 1.30.8，启动主备的本机合成库存接口：

| 路由情况 | 上游结果 | 客户端 |
| --- | --- | --- |
| 主正常 | 200 | 主返回 7 |
| 主 503 且关闭 fallback | 503 | 503，没有访问备用 |
| 主 503，备用正常 | 503, 200 | 备用返回 7 |
| 主备都 503 | 503, 503 | 503，没有第三次 |

通过接口命中计数同时核对，不连真实仓库或网关；只覆盖 503、健康与备选，不宣称连接、超时或数据同步行为。

[NGINX proxy_next_upstream](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_next_upstream) · [上游测试](https://github.com/nginx/nginx-tests/blob/master/proxy_next_upstream.t) · [官方发布密钥](https://nginx.org/en/pgp_keys.html)

<a id="proxy-budget"></a>
## 商品页只查一次库存，为什么主备各收到两次？

**解决什么业务问题？** 代理允许两次上游尝试，应用收到最终 503 后又发了一次请求。两次代理访问各自都有一次切备机会。只看 Java 重试数或代理最终状态，容易低估源站负载。

**建议怎么使用？** 如果主备都满足当前读请求的新鲜度，且主站 503 只表示该实例故障，把切备交给 NGINX。库存适配器共享 [InventoryReader](../resilience4j-inventory/InventoryReader.java)，使用 `viaFailoverProxy` 把 Resilience4j Retry 限为一次尝试。保留 Bulkhead 的本地并发控制和 CircuitBreaker 对代理最终结果的统计。只有单读源、需要在应用内重试时，参见[直连方案](../resilience4j-inventory/README.md)。其他取舍见[场景页](../../docs/scenarios/inventory-read-availability.md#proxy-budget)。

### 接入和重试边界

```java
// 初始化一次。stockBase 是可信的代理地址，以 /stock/ 结尾。
InventoryReader stock = InventoryReader.viaFailoverProxy(stockBase, 8);
// 在商品详情请求中读取。只有 QUANTITY 有数量。
InventoryReader.Result result = stock.read(sku);
```

8 为示意并发数。示例每个读者用一个许可。代理按[完整配置](reader.conf.template)保留 `/stock/<sku>` 路径，实验只发送 GET。部署时给只读接口单独配置，指向已核对时效的主备。不要把该策略用于预留或扣减。

- `proxy_next_upstream http_503` 显式选择主站 503。`proxy_next_upstream_tries 2` 针对一次代理请求，计入首访。应用端 `maxAttempts(1)` 同样计入首次。直连构造器默认最多三次尝试，不能直接套在这条代理路径上期待总共只访问两次。
- `proxy_next_upstream_timeout 250ms` 限制转交给下一台的时间窗口。主站耗时超过窗口后再回 503，NGINX 可以直接返回该错误。窗口不会在第 250 毫秒终止主站请求。`proxy_read_timeout 1500ms` 限制相邻读取间的等待，Java 单次请求配置 2 秒。页面需要硬截止时，仍需另行核算排队、传输、请求体或响应体处理和取消传播。
- 若 503 的 `Retry-After` 对整个服务生效，给这类路径关闭透明切备。示例 `/respect/` 用 `proxy_next_upstream off`，将 503 和等待建议交给原直连策略。它遇到带头的 503 就停止，无头的 503 仍允许应用重试。若还要求应用不重发，也需限制应用尝试次数。客户端要执行等待时，另看[等待预算](../jdk-http-retry-after-budget/README.md)，本联调不执行该等待算法。

### 在本机复现

使用 JDK 17+、Python 3、[Resilience4j 2.3.0 依赖及离线选项](../resilience4j-inventory/README.md#read-isolation)和本地独立 NGINX 二进制。可用 C 编译器和 make 在已核对的 [NGINX 1.28.0 源码包](https://nginx.org/download/nginx-1.28.0.tar.gz)解包目录构建。实测源包 SHA-256 为 `c6b5c6b086c0df9d3ca3ff5e084c1d0ef909e6038279c71c1c3e985f576ff76a`。保留默认 HTTP 模块，无需安装或重载系统服务。

```sh
# 在解包的 nginx-1.28.0 目录中执行
./configure --without-http_rewrite_module --without-http_gzip_module
make -j3
export NGINX_BIN="$PWD/objs/nginx"
"$NGINX_BIN" -v
```

回到仓库根目录，在同一终端运行。默认用 curl 下载临时 JAR。脚本先验证直连，再启动独立前缀的前台 NGINX 子进程和两个随机回环端口上的合成库存服务，结束时清理。

```sh
sh labs/resilience4j-inventory/verify.sh --proxy
```

### 2026-12-22 实测与判读

macOS 26.5 arm64，Python 3.13.7，NGINX 1.28.0，Resilience4j 2.3.0，Microsoft OpenJDK 17.0.16 和 Corretto 21.0.5 均通过。[Java 断言](../resilience4j-inventory/ProxyReadDemo.java)核对业务结果、熔断状态和重试事件。[回环服务与日志断言](verify_reader.py)逐行核对 URI、最终状态、上游地址顺序、上游状态和等待头，并与主备各自的请求记录对齐。

| 输入 | Java 看到什么 | 代理和源站实际发生什么 |
| --- | --- | --- |
| 反例，默认直连策略接主备，两边都回 503 | 一次读取安排两次重试，最后一次被已打开的熔断器拒绝 | 同一 `/stock/layered` 记录两行 `503, 503`，主备各收两次。 |
| 改用代理专用构造方法，同一实例连续读三次 | 前两次 `UNAVAILABLE`，第二次后已打开，第三次 `CIRCUIT_OPEN` | 三次读取的源站命中数依次为 2、2、0。应用没有安排重试。 |
| 等 5.2 秒，主站仍 503，备用回 200 和数量 0 | 同一实例先半开再关闭，两次都读到 0 | 两行探测都是 `503, 200`。应用恢复仅说明经代理能读到库存，不能证明主站已恢复。 |
| 健康主站、备用真零、约定的商品缺失 | 42、0、`NOT_FOUND` | 分别为 `200`、`503, 200`、`404`。缺失不切备。 |
| 主站等约 700 ms 才发 503 响应头 | 250 ms 窗口下暂不可查，1300 ms 窗口下读到 7 | 窄窗口只有主站，宽窗口多一次备用。两组都收到真实的主站 503。 |
| 主站 `503 + Retry-After: 30` | 允许切备时读到 7，关闭切备时暂不可查 | 切备后最终 200 无该头。关闭切备后最终 503 带 30，未重发。 |

核对下列 JDK 17 输出节选。`seconds` 随本机负载变化。末行统计整套联调，包括反例和不同路径。退出码应为 0。

```text
layered: reads=1 retry_events=2 denied=1 result=CIRCUIT_OPEN
recovery: backup=0 HALF_OPEN -> backup=0 CLOSED
proxy: first=UNAVAILABLE second=UNAVAILABLE third=CIRCUIT_OPEN retry_events=0
/stock/slow upstream=[503] final=503 retry_after=- seconds=0.710
/stock/wait upstream=[503, 200] final=200 retry_after=- seconds=0.001, 0.000
/wide/slow upstream=[503, 200] final=200 retry_after=- seconds=0.709, 0.001
/respect/wait upstream=[503] final=503 retry_after=30 seconds=0.000
verified proxy=14 primary=14 backup=9
```

为稳定复现，测试用 `max_fails=0` 避免一次故障影响后续路由。没有验证生产摘除策略、连接中断后的底层重发、跨多层代理的绝对次数上限、库存同步或页面端到端截止。只读操作没有写入补偿。监控应分别检查主备命中和最终结果，不能只统计 200。

官方资料见 [NGINX 切换条件与时限](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_next_upstream_timeout)、[上游状态与耗时](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#var_upstream_status)、[1.28.0 切换判断](https://raw.githubusercontent.com/nginx/nginx/release-1.28.0/src/http/ngx_http_upstream.c)、[Retry 尝试次数](https://resilience4j.readme.io/docs/retry)和 [HTTP Retry-After](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3)。
