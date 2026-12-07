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
