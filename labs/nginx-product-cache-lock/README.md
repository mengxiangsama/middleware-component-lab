# NGINX：把同一商品的并发冷缓存请求合并回源

## 这个组件在项目中解决什么问题

商城首页同时展示热门商品，发布或缓存失效后，多个请求一起查询同一组公开商品信息。不加限制时，空缓存的请求会一起到商品服务。希望对同一缓存键，只允许一个请求去填充缓存，其他人拿到同样的内容，不让数据库替重复请求一起买单。

## 怎么使用

1. 在 NGINX 的 `http` 内用 `proxy_cache_path` 配缓存目录和共享键区，给商品服务的公开 GET 路由启用 `proxy_cache` 和合理的缓存期限。可复制[配置模板](nginx.conf.template)并将端口替换为测试端口。
2. 对该路由配置 `proxy_cache_lock on`。实验的缓存键包含上游和原始 URI，8 个客户端访问同一 URI。不同 SKU 或不同查询参数不会被合并。锁作用于一个 NGINX 实例的共享缓存，并非跨多个网关实例的全局锁。
3. 商品服务只返回公开目录数据，NGINX 存储并复用这份响应，客户端按正常方式读取。实验记录 `$upstream_cache_status`，并用源站计数核对实际回源次数。会员价、购物车、付费内容、带用户身份的数据不能直接套此配置。

从仓库根目录运行，需要 NGINX 与 Python 3。给 `--nginx` 传本机二进制路径，默认找 PATH 中的 nginx；脚本不读取系统 NGINX 配置。

```sh
python3 -B labs/nginx-product-cache-lock/verify.py --nginx /path/to/nginx
```

使用官方源码复现二进制（需要 Git、编译器和 make）：

```sh
git clone --depth 1 --branch release-1.28.0 https://github.com/nginx/nginx.git /tmp/nginx-cache-lock-source
(cd /tmp/nginx-cache-lock-source && auto/configure --without-http_rewrite_module --without-http_gzip_module && make -j4)
python3 -B labs/nginx-product-cache-lock/verify.py --nginx /tmp/nginx-cache-lock-source/objs/nginx
```

| 场景 | 冷请求数 | 回源 | 客户端结果 |
| --- | ---: | ---: | --- |
| 关锁 | 8 | 8 | 8 次 MISS，内容一致 |
| 开锁 | 8 | 1 | 1 次 MISS、7 次 HIT，内容一致 |
| 两个场景再发一次 | 各 1 | 0 次新增 | 都是 HIT |

实测环境：Debian 13 x86_64、GCC 14.2.0、官方 NGINX 1.28.0，以及 Python 3.12.16 的真实回环源站。测试只覆盖 200 可缓存公开响应，没覆盖超时分支、用户身份、分布式缓存或生产负载。锁等待到 `proxy_cache_lock_timeout` 后请求可能自行回源且不缓存该响应；填充时间超过 `proxy_cache_lock_age` 时也可能放另一个回源请求。应按源站耗时和延迟目标设置，不承诺永远只回源一次。

参考：[NGINX 官方缓存锁文档](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock) · [官方代理模块实现](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/modules/ngx_http_proxy_module.c)
