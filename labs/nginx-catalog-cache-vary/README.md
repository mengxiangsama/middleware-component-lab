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
