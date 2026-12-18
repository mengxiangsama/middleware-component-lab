# NGINX：把同一商品的并发冷缓存请求合并回源

## 这个组件在项目中解决什么问题

商城首页同时展示热门商品，发布或缓存失效后，多个请求一起查询同一组公开商品信息。不加限制时，空缓存的请求会一起到商品服务。希望对同一缓存键，只允许一个请求去填充缓存，其他人拿到同样的内容，不让数据库替重复请求一起买单。

## 怎么使用

1. 在 NGINX 的 `http` 内用 `proxy_cache_path` 配缓存目录和共享键区，给商品服务的公开 GET 路由启用 `proxy_cache` 和合理的缓存期限。可复制[配置模板](nginx.conf.template)并替换两个端口、开关和两项锁时限。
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

实测环境：Debian 13 x86_64、GCC 14.2.0、官方 NGINX 1.28.0，以及 Python 3.12.16 的真实回环源站。测试只覆盖 200 可缓存公开响应，原实验不覆盖用户身份、分布式缓存或生产负载。另见[等待超时实测](#lock-timeout)。锁等待到 `proxy_cache_lock_timeout` 后请求可能自行回源且不缓存该响应；填充时间超过 `proxy_cache_lock_age` 时也可能放另一个回源请求。应按源站耗时和延迟目标设置，不承诺永远只回源一次。

参考：[NGINX 官方缓存锁文档](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock) · [官方代理模块实现](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/modules/ngx_http_proxy_module.c)

<a id="lock-timeout"></a>

## 商品缓存锁等超时，回源结果会填缓存吗？

**解决什么问题？** 大促首页读取一个公开商品。第一个请求读到旧展示价 ¥199，却迟迟没返回；后来的请求不能无限等。它们等超时后可以回源读到 ¥219，但这不代表已经把缓存换成 ¥219。

**怎么使用？** 只在可共享的公开 GET 上开启锁。把 `proxy_cache_lock_timeout` 定为允许客户端等待缓存填充的预算；它不是业务请求的总超时，也不是限制回源量的开关。下面特意让 `lock_age` 远大于测试窗口，只测等待超时，不把“允许另一个填充者”混进来：

```nginx
proxy_cache_lock on;
proxy_cache_lock_timeout 150ms;
proxy_cache_lock_age 20s;
```

超时的请求走真实源站，但其结果不填该缓存。正常填充者仍可写入。若价格发布后禁止返回旧价，改用[可信版本的缓存键](../nginx-recommendation-cache-generation/README.md)或绕开这份公开缓存；不要拿每个请求都回到新价当作缓存锁的承诺。真实下单以业务侧实时可售与成交校验为准。

在仓库根使用前文构建的 NGINX 和 Python 3 运行：

```sh
python3 -B labs/nginx-product-cache-lock/verify_timeout.py --nginx /path/to/nginx
```

[测试](verify_timeout.py)让首个回源读定 ¥199 后一直等待。随后两次请求逐个完成，各自回源读到 ¥219、状态都是 MISS；第二次仍回源说明第一次超时结果没有填缓存。再放行原请求，下一次读到 HIT ¥199，总共 3 次回源。实际 NGINX 1.28.0、Linux x86_64、回环 HTTP；未验证 `lock_age` 到期分支、缓存版本发布、峰值吞吐、多网关和会员价。

参考 [等待超时](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock_timeout) · [填充锁时限](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock_age) · [上游回归](https://github.com/nginx/nginx-tests/blob/master/proxy_cache_lock.t)。
