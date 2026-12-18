# NGINX：把同一商品的并发冷缓存请求合并回源

## 这个组件在项目中解决什么问题

商城首页同时展示热门商品，发布或缓存失效后，多个请求一起查询同一组公开商品信息。不加限制时，空缓存的请求会一起到商品服务。希望正常填充能在锁时限内完成，让同一缓存键只有一个请求去填充，其他人拿到同样的内容，不让数据库替重复请求一起买单。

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

2026-12-04 实测环境：Debian 13 x86_64、GCC 14.2.0、官方 NGINX 1.28.0，以及 Python 3.12.16 的真实回环源站。测试只覆盖 200 可缓存公开响应，原实验不覆盖用户身份、分布式缓存或生产负载。另见[等待超时](#lock-timeout)和[锁龄到期后新价回退](#lock-age)两组实测。锁等待到 `proxy_cache_lock_timeout` 后请求可能自行回源且不缓存该响应；填充时间超过 `proxy_cache_lock_age` 时也可能放另一个回源请求。应按源站耗时和延迟目标设置，不承诺永远只回源一次。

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

[测试](verify_timeout.py)让首个回源读定 ¥199 后一直等待。随后两次请求逐个完成，各自回源读到 ¥219、状态都是 MISS；第二次仍回源说明第一次超时结果没有填缓存。再放行原请求，下一次读到 HIT ¥199，总共 3 次回源。2026-12-18 13:00（北京时间）实测 NGINX 1.28.0、Linux x86_64、回环 HTTP；这组未验证 `lock_age` 到期分支、缓存版本发布、峰值吞吐、多网关和会员价。

参考 [等待超时](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock_timeout) · [填充锁时限](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock_age) · [上游回归](https://github.com/nginx/nginx-tests/blob/master/proxy_cache_lock.t)。

<a id="lock-age"></a>

## 公开价已经命中新价，怎样防止晚到的旧价覆盖？

**解决什么业务问题？** [同一公开商品](../../docs/scenarios/box-list-price-view.md#public-cache-lock-age)从 ¥199 改到 ¥219。后一个请求先拿到新价，下一次也确实 HIT 新价。为什么旧请求一结束，访问者又读到 ¥199？

**建议怎么使用？** 先按网关实例、缓存键、报价版本和时间顺序核对访问记录，确认同一实例、同一键是否有过新价 HIT。不同网关可能只是缓存内容不同。若只有 MISS，参照[等待超时](#lock-timeout)。若新价已入缓存又回退，查同键是否有重叠的填充者。超过锁龄允许另一请求回源填充，原填充者仍有机会写入。延长锁龄能减少重叠，但无法保证写入按报价版本排序。

对允许暂时读旧的目录，可以只用前文的锁和短缓存期限。发布新版后要求新请求隔离旧写入时，先确保报价源站已能按版本读不可变快照。然后从受控配置选版本，同时决定缓存键和回源头。下面是[模板](nginx.conf.template)的改动位置，`18` 为新版，时限只用于制造竞争。

```nginx
# http 内，统一发布版本，不让访客选版
map $host $catalog_revision { default 18; }

# 在原 location /public/catalog/ 内替换键、锁配置，并添加回源头
proxy_set_header X-Catalog-Revision $catalog_revision;
proxy_cache_key "$catalog_revision|$scheme$proxy_host$request_uri";
proxy_cache_lock on;
proxy_cache_lock_age 250ms;
proxy_cache_lock_timeout 10s;
```

范围限定为单站点、单币种、无身份差异的公开 GET。源站只信任受控网关的头，按版本查价，缺版时返回不可缓存的错误，避免拿当前价格冒充指定版。重试读取相同快照。发布故障时先暂停切换，可用新代号重新发布确认过的旧内容。版本占额外缓存空间，旧条目依靠过期和淘汰回收。没有快照能力时，要求实时价格的接口应直查权威源。另见[通过内部 URI 选快照](../nginx-recommendation-cache-generation/README.md)。

### 复现及验收

从仓库根用上文构建的 NGINX 和 Python 3.11+ 标准库运行。用本地二进制的实际路径替换占位符。脚本只重载自己启动的临时实例。

```sh
python3 -B labs/nginx-product-cache-lock/verify_age.py --nginx /path/to/nginx
python3 -B -O labs/nginx-product-cache-lock/verify_timeout.py --nginx /path/to/nginx
```

[实验脚本](verify_age.py)借用[启动器](verify.py)，每组用独立回环端口和临时目录。首请求从源站读定 19900 分后暂不响应。随后改价，保持 URI 不变，等第二次请求填完并读到 21900 分的 HIT，才放行首请求。两组换版都先校验配置，再向本组主进程发 HUP，保持同一缓存目录和共享区。确认新进程开始接单，旧进程退出后再查最终 HIT。客户端每次都带版本 999，源站只收到网关指定的值。

| 实验 | 源站选价 | 缓存键 | 最后一次读取 |
| --- | --- | --- | --- |
| live | 同一进程配置，源站当前价从 199 变 219 | 共用 | 又命中 199 |
| reload | 重载把回源版本从 17 改成 18 | 共用 | 仍回退到 199 |
| versioned | 同样重载，从快照 17 切到 18 | 带版本 | 新版仍命中 219 |

2026-12-18 在 macOS 26.5 arm64、Apple clang 21.0.0、官方 NGINX 1.28.0 源码构建、Python 3.13.7 回环 HTTP 源站实测。普通模式两次及 `-O` 一次输出一致。同机回归开锁后 8 个请求回源 1 次、关锁回源 8 次，内部 URI 选版时第 18 版命中 219。

```text
nginx version: nginx/1.28.0
PASS live: MISS 21900, HIT 21900, late MISS 19900, final HIT 19900, origin=2
PASS reload: MISS 21900, HIT 21900, late MISS 19900, final HIT 19900, origin=2
PASS versioned: MISS 21900, HIT 21900, late MISS 19900, final HIT 21900, origin=2
```

[等待超时对照](verify_timeout.py)原先把请求放在 Python 的 `assert` 里，打开优化后只发 1 次业务请求也会打印通过。改为显式检查后，`-O` 实测 4 次业务请求、3 次回源，两个新价 MISS 后最终命中旧价。两种锁时限的验收不能只看最后一次价格。

仍在途的旧请求拿到旧价。实验只核对新版键的最终值，未回查旧键。未测实际报价发布系统、缺版与回滚、多网关或 CDN、会员价及吞吐。下单仍应在业务端核定成交价。

参考 [锁龄](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock_age) · [缓存键](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_key) · [回源头](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header) · [map](https://nginx.org/en/docs/http/ngx_http_map_module.html) · [平滑重载](https://nginx.org/en/docs/control.html) · [上游用例](https://github.com/nginx/nginx-tests/blob/master/proxy_cache_lock_age.t) · [1.28.0 文件缓存实现](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_file_cache.c)。
