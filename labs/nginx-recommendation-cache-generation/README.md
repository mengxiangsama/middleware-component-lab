# NGINX：隔离推荐价缓存的快照版本

## 解决什么问题，怎么使用

商品最低在售价从 199 元变成 219 元时，单商品接口和混合推荐接口可能都缓存了旧价。一个更新前开始的请求还可能在更新后才填完缓存。这个例子不做全局清缓存，而是让报告读取方选择已知的新快照版本。晚到的老请求只会填它原本的键。

准备 NGINX 1.28.0 和 Python 3.11+，从仓库根目录运行：

```sh
python3 -B labs/nginx-recommendation-cache-generation/verify.py /path/to/nginx
```

可从 [NGINX 官方 1.28.0 源码](https://github.com/nginx/nginx/tree/release-1.28.0) 构建：`auto/configure --without-http_rewrite_module --without-http_gzip_module && make -j4`，二进制为 `objs/nginx`。

## 接入步骤

1. 商品数据更新提交后，由应用明确发布新的快照版本。版本要匹配所读数据；如果从副本读到旧数据或提交更新前就发出新版本，单靠缓存键不会修好。测试由夹具手动切换，所以不验证真实发布协议。
2. 阅读方使用可信的当期版本；把它连同路由以及其他实际决定内容的范围纳入缓存键。示例通过内部受控的测试 URI 表达选择，例如 `/batch?generation=18`。不要让公开请求凭任意版本号无界创建缓存条目，或依赖过期客户端自己切换版本。
3. NGINX 用 `proxy_cache_key $scheme$proxy_host$request_uri`，保留查询参数版本。旧版本允许在受控期限内自然退场。单商品和混合列表是独立键，两者都需随版本变更；实际按多个 SPU 动态组合时，更简单的方案可能是在应用层缓存每个 SPU 摘要再组合列表。
4. 只缓存可共享的公开推荐数据。会员价或购物车不能按此键共享。下单时以确定的 SKU 当前状态、库存和实际成交价为准，不使用缓存最低展示价结算。

## 如何核对

脚本启动真实 NGINX 和回环 HTTP 源站。先预热两个不带版本的 URI，两者更新后仍是 199 元 HIT。另一个旧版请求在源站读到 199 元后暂停；发布新版后，相同 SKU 在新版路径读到 219 元。放行旧请求后，旧键是 199 元 HIT，新键仍是 219 元 HIT。用线程事件确保旧请求真的晚于新请求完成，不靠睡眠猜顺序。

实验未接数据库、分布式缓存、客户端版本传播或生产流量，不保证所有消费者会立刻切换新版本。

[NGINX 代理缓存键](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_key) · [官方代理模块实现](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/modules/ngx_http_proxy_module.c)
