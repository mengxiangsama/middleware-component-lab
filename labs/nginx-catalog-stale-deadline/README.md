# NGINX：`stale-if-error` 能限制 HTTP 503 时返回旧商品介绍吗？

**解决什么问题？** 商品介绍可以在短暂故障时展示旧版，但库存不能返回过期数量。上线前还要判断：源站正常发出 HTTP 503 和源站断开连接时，同一条缓存宽限规则是否都生效？

**怎么使用？** 在公开介绍成功响应中设 `Cache-Control: public, max-age=3, stale-if-error=7`，并在测试路由用 `proxy_cache_use_stale off;` 覆盖可能继承的指令。先分别模拟 HTTP 503 和“尚未发响应头就断开”。NGINX 1.28.0 在本例中只对后者应用这段头部宽限；HTTP 503 路径不会仅凭头部回退。加上 `proxy_cache_use_stale http_503;` 虽能让 503 回退，却超出了头部的 7 秒限制。库存路由用 `proxy_cache off;`，一直读实时结果。

## 业务场景与接入点

商品介绍初始为 v1，实时库存在故障前为 7 件。缓存预热后，源站暂时不可用。三路缓存键独立：

- `/header-503`：源站返回 503，代理只有响应头的宽限。
- `/directive`：同一个源站返回同一个 503，代理再明确配置 `proxy_cache_use_stale http_503;`。
- `/header-disconnect`：同样的响应头策略，但源站直接断开连接。故障开始前的内容与另外两路相同。

恢复后介绍为 v2、实时库存为 2。完整可运行配置见 [nginx.conf.template](nginx.conf.template)。三个路由采用的是同一个公开介绍响应头，差异在故障和代理处理。简化配置的接入点如下：

```nginx
# http 中声明缓存区；server 中分别路由。
proxy_cache_path /var/cache/nginx/catalog keys_zone=catalog:10m inactive=30m;

# 下列 location 放入已有 server，下游名称换成实际定义的 upstream。
location = /description {
    proxy_cache catalog;
    proxy_cache_use_stale off;
    proxy_pass http://catalog_backend;
}
location = /stock {
    proxy_cache off;
    proxy_pass http://stock_backend;
}
```

如果业务要求“收到真正的 503 时也只回退几秒”，不要把上面的两种 NGINX 设置误当作完整方案。应在有可核对的快照时间与过期规则的应用层，或明确支持该故障场景的网关中实施，再针对持续 503 跑验收。不要用 `inactive` 代替过期约束；它是没有被访问的条目清理条件。不要由商品介绍缓存提供库存、个性化价格或下单资格。

## 实际运行与核对

需 Linux、C 编译器、make、curl、tar 和 Python 3。脚本构建 NGINX 1.28.0、在回环地址启动代理和可切换状态的 HTTP 源站，不需 Docker。3 秒和 7 秒只为缩短本例运行。

```sh
sh labs/nginx-catalog-stale-deadline/verify.sh
```

| 阶段 | 仅头部 + 源站 503 | 指令 + 源站 503 | 仅头部 + 断开 | 库存 |
| --- | --- | --- | --- | --- |
| 预热 | MISS 后 HIT，v1 | MISS 后 HIT，v1 | MISS 后 HIT，v1 | 200，7 件 |
| 约 4.5 秒，已过新鲜期，仍在宽限内 | 503 EXPIRED | 200 STALE，v1 | 200 STALE，v1 | 503 |
| 约 12 秒，已超过宽限期 | 503 EXPIRED | 200 STALE，v1 | 502 EXPIRED | 503 |
| 恢复 | 200，v2 | 200，v2 | 200，v2 | 200，2 件 |

测试检查回源次数：预热后的 HIT 不访问源站，故障阶段各路每次都回源，恢复后的累计为普通介绍 8 次、断开测试介绍 4 次、库存 4 次。用单调时钟留出 HTTP 秒级取整余量。只验证本版本单节点、无重试到第二上游、HTTP 503 与无响应头断开；不外推至其他版本、CDN 或其他故障类型。

[NGINX 指令与头部优先级](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_use_stale)解释指令优先；1.28.0 实现里，[普通错误状态](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_upstream.c#L2571-L2630)和[连接错误](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_upstream.c#L4175-L4195)经过不同的判断。静态描述与库存分路的基础篇见 [商品介绍与库存](../nginx-catalog-stale-stock/README.md)。
