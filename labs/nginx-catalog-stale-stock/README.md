# NGINX：商品介绍允许旧缓存，库存失败时不报旧数量

**解决什么问题**：商品详情上游短暂返回 503。不含价格和库存的公开介绍可以先展示旧版，但提交订单依赖的库存不能用旧数量顶替失败。

**怎么使用**：把公开介绍与库存接口分成独立 location。只为公开内容启用缓存和 `proxy_cache_use_stale http_503`，对库存关闭缓存和使用旧响应。运行需要 Bash 或 sh、curl、tar、GNU Make、C 编译器及 Python 3；脚本从 nginx.org 下载并在临时目录构建 NGINX 1.28.0：

```bash
sh labs/nginx-catalog-stale-stock/verify.sh
```

## 接入代理

```nginx
# http 块
proxy_cache_path cache keys_zone=public_catalog:1m max_size=10m inactive=1m;
# 下列 location 放入 server 块
location = /catalog {
    proxy_pass http://catalog_backend;
    proxy_cache public_catalog;
    proxy_cache_valid 200 1s;
    proxy_cache_use_stale http_503;
    add_header X-Lab-Cache $upstream_cache_status always;
}
location = /stock {
    proxy_pass http://inventory_backend;
    proxy_cache off;
    proxy_cache_use_stale off;
}
```

只复用适合共享的公开 GET 内容，不放登录态、专属推荐、会员价或库存入同一缓存路由。库存接口失败时页面应显示“暂不可确认”，真正下单仍由库存服务核对库存。示例中的 1 秒仅方便让缓存过期；`inactive` 是长时间未被访问的清理条件，不是持续访问时的最大陈旧时长。若业务有明确的旧内容时间上限，要另行以测试证明配置能执行上限，不能直接套这个开关。

## 核对结果

| 上游状态 | 商品介绍 | 库存 |
| --- | --- | --- |
| 初始正常 | 200，首次 MISS，随后 HIT，内容 v1。 | 200，实时 7 件。 |
| 缓存过期后上游返回 503 | 200，STALE，仍是 v1。 | 503，不回旧的 7 件。 |
| 上游恢复 | 200，EXPIRED 后取得 v2，随后 HIT。 | 200，实时 2 件。 |

用真实 NGINX 与本地 HTTP 上游验证状态、缓存头及响应正文。不测 Ingress 控制器、CDN、跨实例缓存、机器时钟偏差或高并发。 [NGINX proxy_cache_use_stale](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_use_stale) · [上游缓存状态](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#var_upstream_cache_status)
