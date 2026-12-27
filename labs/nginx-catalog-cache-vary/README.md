# NGINX 代理缓存按压缩协商区分公开商品目录

**解决什么问题？** 商城发一份无权限限制的公开商品 CSV。浏览器接受 gzip；只接受原文的同步脚本也来下同一 URL。源站能按请求正确给 gzip 或原文，但未声明 `Vary` 时，先缓存的 gzip 可能通过 200 响应交给只接受原文的脚本。脚本解析 CSV 就会失败。

**怎么使用？** 让源站对同一 URL 的 gzip **和**原文都发送 `Vary: Accept-Encoding`，gzip 表示另带 `Content-Encoding: gzip`。NGINX 代理保留这个 `Vary` 的缓存语义，也把它传给下游。不要在该路由忽略或隐藏 `Vary`。如果合同只需要原文，更简单的是不协商压缩、固定使用原文；不是在代理里删除响应头。

1. **源站**根据客户端支持的编码选择表示，返回正确的 Content-Type、Content-Encoding、长度和 Vary。例程的回环源站只有两个固定测试输入，不是通用 Accept-Encoding 解析器。如果还有别的协商维度，要保留原有 Vary 字段，不要覆盖。
2. **代理**分配 `proxy_cache_path`，只给明确公开、无会话或用户差异的 GET 路由启用缓存。[最小 NGINX 配置](nginx.conf.template)对准实验源站，默认透传客户端 Accept-Encoding。不把订单、会员价、库存确认或私有报表接到这个共享缓存。上线修复时换新版本 URL 或受控失效受影响的旧条目，别假设头还没重新回源就能自动补上。
3. **验收**既看冷缓存，也看暖缓存。对不同编码顺序各跑一次，核对 200、Vary、Content-Encoding、响应原始字节、解压后精确 SKU 与件数。诊断头 `X-Lab-Cache` 只为实验展示 `MISS/HIT`，不是业务发布凭证。若两个表示解码后内容仍不一致，另查[同版预压缩文件](../caddy-shipment-precompressed/README.md)。

## 运行

Linux x86_64；需 Python 3、C 编译器、make、curl、tar 与下载网络。无 Docker 或 Python 外部包。从仓库根：

```sh
sh labs/nginx-catalog-cache-vary/verify.sh
```

2026-12-24，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、从 NGINX 官方源码编译 1.28.0。两端仅监听本机：

| 场景 | 结果 |
| --- | --- |
| 直连无 Vary 的源站 | gzip 请求返回 gzip；identity 请求返回原文 |
| 通过代理：无 Vary、先 gzip 后 identity | 后者是缓存 HIT、200，但收到 gzip 字节；没回源 |
| 源站两种表示都加 Vary | 两种预热顺序均各自先 MISS 再 HIT；每种只回源一次，解码结果都有 SKU `000021`、`000038`，共 7 件 |

[实测代码](verify.py)未启用 NGINX 自身 gzip 模块，只测源站协商及 NGINX 代理缓存。未测外部 CDN、鉴权请求、范围下载、其他编码、真实商品 API 或正式发布。

参考 [NGINX proxy_cache](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache)、[官方反向代理示例](https://nginx.org/en/docs/beginners_guide.html#proxy)与 [1.28.0 文件缓存源码](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_file_cache.c)。

<a id="rollout"></a>

## 源站修好了，旧 gzip 如何退出使用？

[公开商品同步](../../docs/scenarios/public-catalog-cache-encoding.md#rollout)需要保持请求路径时，先确认直连的 gzip 和 identity 均返回正确内容和 Vary。只在这个公开路由的 [location](nginx.conf.template) 中为缓存键加版本。示例只有一个公开站点，项目已有域名、查询参数或其他区分条件时要保留，不能直接缩减为示例字段。

```nginx
proxy_cache_key "catalog-v2|$scheme|$proxy_host|$request_uri";
```

在仓库根运行 [verify.sh](verify.sh)，需要 Python 3、C 编译器、make、curl 和 tar。

```sh
sh labs/nginx-catalog-cache-vary/verify.sh
```

[rollout](verify.py) 保持源站、请求路径和磁盘目录不变，代理进程按顺序使用回环临时端口。先让无 Vary 的 gzip 进入旧键，再修源站。直连正确后原文请求仍命中 gzip，代理重启也一样。换新键后每种编码各回源一次，再访问都命中。旧条目有效期内回退键会复发。恢复新键后同时核对字节、商品编号、数量和回源次数。恢复时依次请求 gzip、gzip、identity、gzip、identity、gzip。两次都观察到第一次命中后仍有回源，每次 MISS 都对应一次源站请求，最后两种表示均命中。不要把这组命中顺序当作其他环境的保证。

2026-12-27，macOS 26.5 arm64、CPython 3.13.7、NGINX 1.28.0，两次独立编译运行均通过原冷暖缓存对照和下列检查。

```text
resume: HIT MISS MISS HIT HIT HIT
rollout: fixed-origin=ok restart=stale v2=MISS/HIT rollback=stale restored=ok units=7
```

新键需要预留回源容量。若配置回退必须保留旧键，应先让受影响的条目过期或对其受控失效，再复查两种顺序。此次未验证批量失效、滚动发布和外层代理。

[缓存键配置](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_key) · [缓存实现](https://raw.githubusercontent.com/nginx/nginx/release-1.28.0/src/http/ngx_http_file_cache.c)

<a id="emergency"></a>

## 商品同步脚本急需原文，如何临时绕过有问题的代理缓存？

先直连验证两种编码和商品内容。只有源站能承担全部请求时，才对[受影响的公开 CSV](../../docs/scenarios/public-catalog-cache-encoding.md#emergency)在原有代理 location 中同时加入下列指令。实验用固定值，实际应限定范围和时间，避免把开关交给任意客户端。

```nginx
proxy_cache_bypass 1;
proxy_no_cache 1;
```

沿用上节依赖，从仓库根运行 [verify.sh](verify.sh)。

```sh
sh labs/nginx-catalog-cache-vary/verify.sh
```

[emergency](verify.py) 复用已修复的源站和原缓存目录，分别用旧路径和新路径核对读写。2026-12-27，macOS 26.5 arm64、CPython 3.13.7、NGINX 1.28.0，两次完整运行末行一致。

```text
no-store-only=stale bypass-only=saved both=4/4-origin restore=old-HIT,new-MISS/HIT
```

- 只停写时，原文请求命中旧 gzip，源站计数不变。只绕读时，另一新路径首次 BYPASS，恢复普通配置即 HIT，两次合计只回源一次。
- 同时开启时，旧路径请求原文两次，新路径请求 gzip 两次，均为 BYPASS。逐次核对编码与解码后的两条 SKU，共 7 件。两条路径的回源计数各增加 2。
- 直接撤掉开关，旧路径又命中错误正文，新路径先 MISS 再 HIT。绕过不会删除旧条目。恢复前按[新键切换](#rollout)隔离旧数据，复查冷暖响应和源站负载。若仍错误，先查源站及其他缓存层，避免盲目重试。

stale 表示内容不适用，实际返回的缓存状态是 HIT。此例用独立进程依次加载配置，未验证在线重载、外层 CDN 或高峰容量。

[NGINX 绕过读取](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_bypass) · [禁止写入](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_no_cache)
