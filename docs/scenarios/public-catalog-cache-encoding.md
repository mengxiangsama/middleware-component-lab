# 公开商品 CSV 接口返回 200，为什么脚本拿到 gzip 字节？

**解决什么问题？** 同一个公开 CSV 路径，浏览器接受 gzip，同步脚本只接受原文。浏览器先访问后，脚本拿到 200 却不能按 CSV 解析。先比直连源站与 NGINX 暖缓存的响应编码：源站给得对不代表共享缓存也按编码区分。

**建议怎么使用？** 如果源站要同时交付压缩和原文，两边都发 `Vary: Accept-Encoding`，代理保留这个头及其缓存语义，并处理已经缓存的无 Vary 响应。没有明确共享资格的商品详情、会员价或私人报表不纳入这个方案。

| 方案 | 何时选 | 证据 |
| --- | --- | --- |
| 源站协商，NGINX 区分表示 | 有不同编码能力的客户端，内容完全公开 | [实测、配置与核对](../../labs/nginx-catalog-cache-vary/README.md) · [运行脚本](../../labs/nginx-catalog-cache-vary/verify.sh) · [独立回源计数](../../labs/nginx-catalog-cache-vary/verify.py) |
| 固定原文或对问题路由暂关共享缓存 | 先保证兼容，能接受更多带宽或回源 | 未在本轮测试吞吐和恢复 |
| 校验预压缩文件与原文同版 | 编码各自正确，但解压后行数或商品不同 | [Caddy 同版文件实测](../../labs/caddy-shipment-precompressed/README.md)，非 NGINX 缓存 |

源站负责选编码和标记，NGINX 负责正确复用表示，客户端用冷、暖缓存各核对两次。运行 `sh labs/nginx-catalog-cache-vary/verify.sh`。NGINX 1.28.0 实测：漏 Vary 时 identity 命中 gzip；补齐后两种顺序都不会串，两个 SKU 和总量 7 一致。仅回环、合成公开 CSV。
