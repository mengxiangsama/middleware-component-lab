# Node.js DNS：库存查询客户端何时该放弃旧地址

## 这个组件在项目中解决什么问题

库存查询服务滚动更新后，DNS 可能已经指向新地址，但应用还保存着旧的多个地址。如果客户端固定缓存很久，可能向已下线的旧实例发请求。这里用 Node.js 的真实 DNS 查询取得 A 记录及 TTL，整组按最短的 TTL 到期，不把临时解析失败当成域名不存在。

## 怎么使用

1. `Resolver.resolve4(hostname, { ttl: true })` 返回 IPv4 地址和对应 TTL 秒数。已有代码若使用 `dns.lookup()`，注意它走系统名称解析，本例是显式 DNS 查询，两者不能直接当作同一接口。
2. 缓存整组记录时，以最短 TTL 作为上限，用单调时间计算；TTL 为 0 则不保留。这个例子在请求发起时起算，较慢的查询也不会把旧地址延寿。
3. 分开处理名称不存在和临时解析失败，例如日志记录 `ENOTFOUND`、`ESERVFAIL`。本例只缓存成功应答，不实现 DNS 负缓存、并发合并或失败后继续用旧地址；真实连接池还需保证不会无限期复用既有连接。

从仓库根目录运行，需要 Node.js 和 Python 3，测试只对隔离回环 UDP 夹具发查询，不改系统 DNS 配置：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/node-dns-stock-ttl/requirements.txt
.venv/bin/python -B labs/node-dns-stock-ttl/verify.py
```

| 权威夹具应答 | 实测 |
| --- | --- |
| 两个旧地址，TTL 30 秒和 10 秒 | 在测试时钟 9.999 秒时不发新查询，10 秒后重新解析 |
| 更新应答为新地址，TTL=0 | 下一次再次查，拿到之后的地址 |
| 名称不存在、解析服务临时失败 | 实际分别得到 ENOTFOUND、ESERVFAIL；临时失败后的新查询可成功 |

Debian 13 x86_64、Node.js 24.22.3、CPython 3.12.16、dnslib 0.9.26。DNS 请求实际走本机 UDP，缓存计时由测试主动推进；没有访问真实域名，没测本机系统解析、IPv6、搜索后缀、DNS 负缓存或生产 Kubernetes 更新。已有 [CoreDNS 条件转发](../coredns-conditional-forwarding/README.md)解决服务端如何选权威域，本例只看应用端。

参考：[Node.js 官方 DNS API](https://nodejs.org/api/dns.html#resolverresolve4hostname-options) · [Node.js 24 DNS 源文档](https://github.com/nodejs/node/blob/v24.x/doc/api/dns.md) · [dnslib 0.9.26 上游](https://github.com/paulc/dnslib/tree/0.9.26)
