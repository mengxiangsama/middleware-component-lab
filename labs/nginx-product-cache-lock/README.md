# NGINX：把同一商品的并发冷缓存请求合并回源

## 这个组件在项目中解决什么问题

商城首页同时展示热门商品，发布或缓存失效后，多个请求一起查询同一组公开商品信息。不加限制时，空缓存的请求会一起到商品服务。希望正常填充能在锁时限内完成，让同一缓存键只有一个请求去填充，其他人拿到同样的内容，不让数据库替重复请求一起买单。

## 怎么使用

1. 在 NGINX 的 `http` 内用 `proxy_cache_path` 配缓存目录和共享键区，给商品服务的公开 GET 路由启用 `proxy_cache` 和合理的缓存期限。可复制[配置模板](nginx.conf.template)并替换两个端口、开关和两项锁时限。
2. 对该路由配置 `proxy_cache_lock on`。实验的缓存键包含上游和原始 URI，8 个客户端访问同一 URI。不同 SKU 或不同查询参数不会被合并。锁作用于一个 NGINX 实例的共享缓存，并非跨多个网关实例的全局锁。
3. 商品服务只返回公开目录数据，NGINX 存储并复用这份响应，客户端按正常方式读取。实验记录 `$upstream_cache_status`，并用源站计数核对实际回源次数。会员价、购物车、付费内容、带用户身份的数据不能直接套此配置。多入口分别指定版本时，先查[公开价如何共同选版](#shared-selection)。版本相同但冷读金额不对时，查[逐次回源核验](#checked-refill)。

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

<a id="price-pool"></a>

## 同一商品在两台网关都 HIT，价格为什么来回跳？

**解决什么业务问题？** 同一访客连续刷新 `GET /public/catalog/SKU-100`，A 报 ¥219，B 报 ¥199。两边的缓存都没过期，键里也都有版本。只换 A 的配置就能复现，原因是两台网关选了不同的报价版。先按请求顺序比对网关、选版、源站快照号和金额。只有同一台、同一个键发生回退时，才优先检查[慢回源晚写](#lock-age)。

**建议怎么使用？** 对允许共享的单币种公开价，若有一个可信入口和可按版本读取的不可变报价，让入口决定版本，缓存节点按这个版本读写。发布前分别检查每条回源路径，再预热并切入口。代价是多一层控制、暂存多版，且一条路径缺版就要推迟切换。允许短时混价可以保留逐台更新。源站只能查当前价且不允许读旧时，直接核对权威报价，不能只给缓存键加编号。[按访客定价与结算边界](../../docs/scenarios/box-list-price-view.md#public-cache-pool)。

### 接入和失败处理

1. 在商品列表公开 GET 前放[入口配置](edge.conf.template)。入口不缓存，按默认轮询分发，覆盖外部 `X-Catalog-Revision`，清掉 `X-Release-Probe`。实验关闭上游切换，避免另一台的成功掩盖故障。每次请求都用新连接，测试会伪造 999 或旧版 17，并要求普通读仍能 HIT。
2. 两台缓存各自使用[基础配置](nginx.conf.template)。[verify_pool.py](verify_pool.py) 的 `cache_config` 从同一个 `map` 取版本，写进缓存键和回源头。仅接受实验清单 17、18、19，其他值映射为 invalid，合成源拒绝未知版本。每个实例单 worker、独立端口、PID 文件、缓存目录，200 响应缓存 30 秒。实验只监听回环。实际部署要限制内层端口仅向入口与受控发布端开放，诊断头和就绪探针留在内网。
3. 发布程序调用 `publish`。先用 `preflight` 直连每台缓存，带探测头读候选版。`proxy_cache_bypass` 让探测跳过已有副本，`proxy_no_cache` 阻止探测响应污染副本。逐台核对状态、节点、选版、快照号和完整报价，预期值来自固定清单。任一缺版或错价就保留原入口。修好回源后按同一候选版重新验所有节点，不能把错误内容正式发布后再原号改价。
4. 去掉探测头逐台预热，再读必须 HIT 且内容正确。随后 `switch` 用 `nginx -t` 验候选文件，在同目录替换配置，向本实验 master 发 HUP，等旧 worker 退出并核对新进程与版本。新读核对两台均命中，无新增回源。要撤回 18，用**新版本 19** 发布经确认的旧价，重复上述步骤。核对的是 19 的快照和回源计数，仅见 ¥199 无法区分回滚与残留的 17。

线上发布应串行，重复指令先核对线上版本及内容，已生效且一致可直接返回。重载结果不明时暂停发布，逐项比对磁盘配置、在线 worker 与业务读，再决定恢复或重试。这里的脚本按固定顺序演示，没有实现多发布者仲裁、重载失败自动恢复或撤回在途响应。

### 运行与核对

从仓库根运行。用本页开头的构建命令得到 NGINX，或指定现有二进制。需要 Python 3.10+ 标准库和支持 HUP 的系统，无需安装服务。脚本复用[进程管理](verify.py)、[进程退出检查](verify_age.py)和[报价样本](verify_timeout.py)，每次临时启动两个独立缓存、一个入口和一个按节点注入故障的 HTTP 源站，退出时关闭并移除临时目录。

```sh
NGINX=/tmp/nginx-cache-lock-source/objs/nginx
python3 -B labs/nginx-product-cache-lock/verify_pool.py --nginx "$NGINX"
python3 -B -O labs/nginx-product-cache-lock/verify_pool.py --nginx "$NGINX"
```

2026-12-20，macOS 26.5 arm64、Python 3.13.7、Apple clang 21.0.0、[NGINX 1.28.0 源码](https://github.com/nginx/nginx/tree/481d28cb4e04c8096b9b6134856891dc52ecc68f)，构建参数同页首。普通模式两次与优化模式一次输出一致，金额单位为分。

```text
nginx version: nginx/1.28.0
PASS independent rollout: A HIT 21900 -> B HIT 19900, both versioned
PASS candidate 18: B HIT 21900 but BYPASS 503; entry kept 17, A/B HIT 19900
PASS candidate 18: B BYPASS 200 tagged 18 but 19900; entry kept 17, B still HIT 21900 on 18
PASS entry 18: A/B HIT 21900, forged headers ignored, 4 reads, 0 new fills
PASS entry 19: A/B HIT 19900, forged headers ignored, 4 reads, 0 new fills
PASS origin: 17=2, 18=7+one 503, rollback 19=4; fresh keys on both gateways
```

第一行 PASS 来自分别选版的对照组。其余行是全新的一组实例。两次拒绝发布都核对入口配置、worker 和公开读仍保持原状。18 的 7 次 200 含一次**版本号正确但内容错误**的探测，另有一次 503。19 的 4 次回源是 A、B 各探测一次、填充一次。独立副本中分别删除 `proxy_no_cache`、`proxy_cache_bypass` 或键中的版本，脚本均按预期失败，分别发现错误覆盖、误读缓存和旧键复用。

这组实验仅实测同机单入口、两台真实 NGINX 缓存和一个 SKU 的合成 HTTP 报价。没有测真实报价库发布、跨机多入口切换、全量商品、探测后源站再失效或 CDN。不能从四次新读推断所有并发流量原子换版。

官方参考：[轮询](https://nginx.org/en/docs/http/ngx_http_upstream_module.html) · [重试控制](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_next_upstream) · [覆盖请求头](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header) · [绕过读取](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_bypass) · [禁止写入](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_no_cache) · [官方测试](https://github.com/nginx/nginx-tests/blob/master/proxy_cache_bypass.t) · [重载](https://nginx.org/en/docs/control.html)。

<a id="shared-selection"></a>

## 两个入口各有一份配置，怎样让新请求读到同一版公开价？

**解决什么业务问题？** 两个入口都能访问缓存 A 和 B。左入口已把公开价切到 219 元，右入口还在用 199 元。两个缓存都按版本分键，四条访问路径也都能命中。逐台清缓存解决不了入口选版不一致。

**建议怎么使用？** 如果已有[单一可信入口](#price-pool)，只需在那里验价、选版和切换。必须保留多个入口、又不能容忍发布后新请求在不同入口混价时，让各入口在每次读取时查询同一份已提交版本。代价是每个请求都增加一次选版调用，选版不可用时即使还能命中内层缓存，也暂停展示价格。能容忍更新延迟时可以继续逐台切换。

### 接到哪里

```text
公开 GET → 左 / 右入口 → 各自的内部选版端点 → 同一 SQLite 活动版本行
                    ↓ 本次请求选中的版本
                 缓存 A / B → 按指定版本读不可变报价
```

1. 发布端先准备不可变报价和可信的预期内容。本例的 [PRICES 与 preflight](verify_pool.py) 只覆盖一个 SKU、一个币种。每台缓存先绕过已有副本验源，确认快照号、金额和完整正文，再预热并复查 HIT。探测失败不动当前版本。缓存节点不能直接暴露给外部访客。
2. [publish](verify_shared.py) 在网络检查结束后才写 SQLite。用一条条件更新检查当前版等于发布者的基线且候选版更高。提交后再确认结果。并发重复操作只有一条更新能改变状态。更新零行会再读当前版，目标已是当前版则返回 `already-current`，否则返回 `stale`。后者要核对新基线，不能直接改大版号重发。预检成功但条件更新失败时，可能留下未启用的热副本。
3. [入口配置](shared-edge.conf.template)的 `auth_request` 发出内部子请求，在进入缓存池之前取得版本。这是公开报价的选版步骤，不承担会员身份验证。两个入口各调用自己的读端点，读端点每次打开同一文件的只读连接，取完一行即关闭。不要让读端点返回与当前版本无关的成功响应。实验共用一台 Mac 的文件，跨机部署要另行验证能提供一致读的权威来源。
4. `auth_request_set` 取出选版响应头，`map` 只允许已准备的 17、18、19 进入真实缓存池。新增可用版本前要同步入口允许的版本和内层缓存规则。空值或未知版本指向没有可用节点的上游，拒绝请求。外部自带的选版和探测头不传给读端点或内层缓存。缓存键与回源头使用同一版本。入口对外返回 `Cache-Control: no-store`，防止下游另存未分版的同一链接。
5. 这里发布动作的生效点是 SQLite 提交，单个请求的选版点是它读取活动行的时刻。读取 17 后暂停的请求即使在 18 发布后才到达缓存，仍会取 17。同一链接的响应到达顺序可以倒转。若界面同时发出多次刷新，需另行防止迟到结果覆盖新展示。换版和回滚均保留旧快照供在途请求使用，退役策略需结合实际最长请求时间。

### 复现与结果

需要 Python 3.10+ 标准库含 sqlite3、Git、C 编译器和 make。这里另启用 NGINX 的 `http_auth_request` 模块。下面在仓库根执行，编译到新建的临时目录，不安装系统服务。已有同模块二进制时可直接传给脚本。

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  git clone --depth 1 --branch release-1.28.0 https://github.com/nginx/nginx.git "$work/nginx"
  (cd "$work/nginx" && auto/configure --without-http_rewrite_module --without-http_gzip_module --with-http_auth_request_module && make -j3)
  python3 -B labs/nginx-product-cache-lock/verify_shared.py --nginx "$work/nginx/objs/nginx"
  python3 -B -O labs/nginx-product-cache-lock/verify_shared.py --nginx "$work/nginx/objs/nginx"
)
```

**2026-12-21 实测**　macOS 26.5 arm64、Apple clang 21.0.0、NGINX 1.28.0、Python 3.13.7、SQLite 3.50.4。六个独立 NGINX 实例包括两个固定入口作为对照、两个逐请求选版入口和两个共享使用的缓存节点。另有两个 Python 读端点和一个合成报价源。只在回环地址监听。以下金额单位为分。

```text
nginx version: nginx/1.28.0
SQLite 3.50.4
Independent: left A/B HIT 21900 -> right A/B HIT 19900
Preflight: missing and wrong 18 rejected, both entries kept 17
Race: one switch, one replay; right HIT 21900, delayed left HIT 19900, all new reads 21900
Selection: missing/unknown header 503 on left; DB locked 503 on both, restored HIT 21900
Rollback: stale 17->19 rejected, both entries A/B HIT 19=19900, late 17->18 rejected
Left selector offline: left 503, right HIT 19, no extra price reads; 200/503 no-store
```

| 观察点 | 核对方法和恢复动作 |
| --- | --- |
| 左右入口各自配置 | 同一链接在左侧经 A、B 都命中 219 元，右侧经 A、B 都命中 199 元。先查入口使用的版本，再查缓存节点。 |
| 预检失败 | B 已有 18 的热副本，但源站缺版或同版金额错误，两个入口仍走 17。修复报价源后重新验两台。 |
| 两个发布者同时从 17 切 18 | 两个连接各自完成预检，同步开始写。一方切换，另一方读到目标已生效。右侧已返回 219 元，左侧先前读到 17 的请求仍返回 199 元。随后两入口各读 A、B 均命中 219 元。 |
| 选版异常 | 左读端点返回 204 却缺少版本头或填入 999 时，左入口返回 503，右入口仍命中 18。SQLite 独占锁使两端都返回 503，释放后都读到 18。仅左读端点停机时，左侧返回 503，右侧仍可读。恢复读端后要重新核对当前版，不降级到旧价。 |
| 回滚 | 17 为基线的 19 发布被拒，核对当前 18 后用新号 19 恢复 199 元。迟到的 17 → 18 无法覆盖 19。两个入口各自命中 A、B 的 19。 |

[业务断言](verify_shared.py)还核对每次成对热读都实际选版两次、没有新增报价回源，选版路径禁止外部直接访问。独立对照副本分别去掉基线检查、让未知版本进入缓存池、固定发旧版、透传访客选版头或移除 503 的禁止缓存策略，均触发断言失败。

**适用边界**　只测一台机器上的公开商品 GET。只读端使用真实 SQLite，锁故障由独占事务制造。没有联调真实报价库、跨机复制、CDN、会员专属定价或下单扣款。已获准但过时的合法版本无法靠允许列表识别。报价源若在预检后修改同版内容，或版本库整体回档，这套实验没有提供保护。两台缓存仍各自填充，不保证全局一次回源。

[构建参数](https://nginx.org/en/docs/configure.html) · [子请求与示例](https://nginx.org/en/docs/http/ngx_http_auth_request_module.html) · [版本映射](https://nginx.org/en/docs/http/ngx_http_map_module.html) · [请求头与代理](https://nginx.org/en/docs/http/ngx_http_proxy_module.html) · [选版变量的处理源码](https://github.com/nginx/nginx/blob/481d28cb4e04c8096b9b6134856891dc52ecc68f/src/http/modules/ngx_http_auth_request_module.c) · [上游子请求测试](https://github.com/nginx/nginx-tests/blob/master/auth_request.t) · [SQLite 条件更新](https://www.sqlite.org/lang_update.html) · [读写隔离](https://www.sqlite.org/isolation.html) · [更新测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/update.test) · [SQLite 3.50.4 更新实现](https://github.com/sqlite/sqlite/blob/version-3.50.4/src/update.c)

<a id="checked-refill"></a>

## 预检时是 219 元，换了一台空缓存后怎么又变成 199 元？

**解决什么业务问题？** 发布时两台缓存绕过旧副本验源、预热并复查都成功。之后，报价源对 B 仍声称提供第 18 版，却把 219 元改成了 199 元。A 继续命中 219 元，换过磁盘的 B 把 199 元当成第 18 版写进缓存。此时修复报价源，B 仍会返回 199 元。

**建议怎么使用？** 如果能保证快照不可变，优先把版本与内容在发布端绑定，沿用[发布前逐台预检](#price-pool)。无法保证这一点、且宁可临时缺价也不能显示错价时，每次回源都要在发出成功响应前核对完整内容。代价是独立维护可信清单、增加一次读取和缓冲整个小响应。缓存锁可以减少重复回源，不能判断报价是否正确。

### 接入与恢复

1. **发布端**独立确认商品、版本和内容。[APPROVED](verify_refill.py) 固定了 SKU-100 第 18 版的公开价原文，金额单位为分。禁止从正在检查的响应生成清单。这个例子只允许单一币种和一种序列化，空白、字段顺序改变也拒绝。多币种、多市场必须把所有区分报价的维度同时纳入清单和缓存键。
2. **入口与缓存**复用[单入口配置](edge.conf.template)和[按版本分键、预检与预热](verify_pool.py)。入口覆盖访客的版本和探测标记。把 A、B 的 `proxy_pass` 都指向内部核验服务，禁止外部直连缓存和核验服务。只给 200 配置 30 秒缓存，入口不重试另一台。本例从预检前就接入核验，故障期间未切换上游地址或版本。
3. **核验服务**在 [guard_handler 和 validated_read](verify_refill.py) 中按路径和单个版本头查清单。找不到则拒绝，不查源。找到后只向预置的回环地址请求，不转发身份。仅接受 200、唯一匹配的快照号、与批准原文等长的单个长度头以及逐字节一致的正文。响应头只允许日期、服务器、快照号和长度。源站缺版的 503 保留，其余不合约响应返回 502，错误使用 `no-store` 且不携带金额。调用方应显示暂不可报价，不能把异常当零元。
4. **修复**先隔离错价来源，再按独立凭据恢复原版。同键重试只读，没有补写订单或库存的副作用。故障持续期间每次失败仍可能回源，调用方应限制重试。若错误此前已经写进缓存，命中时不会经过核验。先停止使用受污染的键，核对真实报价后按[新版本切换](#price-pool)恢复，不能指望修复源站立即清除旧值。

### 运行和核对

依赖 Python 3.10+ 标准库（复用的测试模块会导入 sqlite3）和带 HTTP 代理与缓存功能的 NGINX。可以使用[上一节的源码构建](#shared-selection)并在临时目录清理前执行以下命令。本例本身无需选版数据库或额外的认证子请求模块。也可从仓库根直接指定现有二进制。

```sh
python3 -B labs/nginx-product-cache-lock/verify_refill.py --nginx /path/to/nginx
python3 -B -O labs/nginx-product-cache-lock/verify_refill.py --nginx /path/to/nginx
```

2026-12-21，macOS 26.5 arm64，Python 3.13.7，NGINX 1.28.0。两组各自启动一个真实入口和两台独立缓存。先确认 A、B 均已预热，再保留 A 和入口，在原端口用空目录替换 B。下列结果来自[业务断言](verify_refill.py)，普通与优化模式相同。

```text
nginx version: nginx/1.28.0
Direct: preflight OK, A HIT 21900, B 18/18 MISS 19900, repaired origin still HIT 19900
Checked: A HIT 21900, cold B wrong price twice 502, duplicate snapshot 502, private 502, missing 503
Repaired B: same key MISS 21900 then HIT 21900, unapproved 17 rejected before origin
```

| 核对项 | 通过条件 |
| --- | --- |
| 不核验回源 | B 选版与响应头都为 18，第一次 MISS 返回 19900，修复源站后仍 HIT 19900。B 只新增一次回源。 |
| 核验回源 | B 连续两次错价、重复快照头、正确正文带私有缓存指令分别返回 502，缺版返回 503。五次均为 MISS，各回源一次，A 每次都 HIT 21900。 |
| 恢复与越界 | B 同键下一次 MISS 21900，随后 HIT 21900。内部直接请求未获批准的 17 返回 502，源站无 17 请求，18 仍命中。 |

独立副本分别去掉正文比对、只读第一个快照头、放行私有响应、用清单替代故障源、忽略请求的版本查清单，五种改动均被断言发现。实验使用同机合成 HTTP 报价源，Python 服务仅用于展示校验次序。未验证真实报价库、清单审批与分发、热缓存清退、多入口共享选版与核验串联、并发重试负载、CDN 或结算。清单本身错误或与版本库一起回档时，这个检查无法识别。

[NGINX 代理缓存配置](https://nginx.org/en/docs/http/ngx_http_proxy_module.html) · [NGINX 1.28.0 上游响应处理](https://github.com/nginx/nginx/blob/481d28cb4e04c8096b9b6134856891dc52ecc68f/src/http/ngx_http_upstream.c) · [官方缓存测试](https://github.com/nginx/nginx-tests/blob/master/proxy_cache.t) · [Python HTTP 客户端](https://docs.python.org/3.13/library/http.client.html) · [Python 3.13.7 读取实现](https://github.com/python/cpython/blob/v3.13.7/Lib/http/client.py) · [测试 HTTP 服务的适用限制](https://docs.python.org/3.13/library/http.server.html)
