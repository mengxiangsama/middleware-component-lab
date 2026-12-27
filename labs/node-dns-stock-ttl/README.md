# Node.js DNS：库存查询客户端何时该放弃旧地址

## 这个组件在项目中解决什么问题

库存查询服务滚动更新后，DNS 可能已经指向新地址，但应用还保存着旧的多个地址。如果客户端固定缓存很久，可能向已下线的旧实例发请求。这里用 Node.js 的真实 DNS 查询取得 A 记录及 TTL，整组按最短的 TTL 到期，不把临时解析失败当成域名不存在。

## 怎么使用

1. `Resolver.resolve4(hostname, { ttl: true })` 返回 IPv4 地址和对应 TTL 秒数。已有代码若使用 `dns.lookup()`，注意它走系统名称解析，本例是显式 DNS 查询，两者不能直接当作同一接口。
2. 缓存整组记录时，以最短 TTL 作为上限，用单调时间计算；TTL 为 0 则不保留。这个例子在请求发起时起算，较慢的查询也不会把旧地址延寿。
3. 分开处理名称不存在和临时解析失败，例如日志记录 `ENOTFOUND`、`ESERVFAIL`。本例只缓存成功应答，按主机[合并在途请求](#dns-refresh)，不实现 DNS 负缓存或失败后继续用旧地址；真实连接池还需保证不会无限期复用既有连接。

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

2026-12-04 原版验证，Debian 13 x86_64、Node.js 24.22.3、CPython 3.12.16、dnslib 0.9.26。DNS 请求实际走本机 UDP，缓存计时由测试主动推进；没有访问真实域名，没测本机系统解析、IPv6、搜索后缀、DNS 负缓存或生产 Kubernetes 更新。已有 [CoreDNS 条件转发](../coredns-conditional-forwarding/README.md)解决服务端如何选权威域，本例只看应用端。

参考：[Node.js 官方 DNS API](https://nodejs.org/api/dns.html#resolverresolve4hostname-options) · [Node.js 24 DNS 源文档](https://github.com/nodejs/node/blob/v24.x/doc/api/dns.md) · [dnslib 0.9.26 上游](https://github.com/paulc/dnslib/tree/0.9.26)

<a id="dns-refresh"></a>

## 库存地址过期后八个页面同时刷新，解析失败会卡住后续请求吗？

[库存读取](../../docs/scenarios/inventory-read-availability.md#dns-refresh)若由应用管理 IPv4 地址，在客户端生命周期内复用 [PositiveCache](verify.mjs)。同一解析配置下用统一的主机名作键。不同租户或不同解析视图需要分开缓存。只让同一主机共享进行中的 Promise，返回各自的数组副本，成功和失败都在 finally 删除在途记录。

- 请求开始时计时，按最短 TTL 设置成功缓存。TTL 为零可供已在等待的调用使用，完成后下一次重新解析。失败不沿用旧地址。单次失败会影响整批等待者，重试需限制次数和总预算。
- 原版在本机 Node.js 22.16.0、c-ares 1.34.5 上把应用时钟推进十秒后仍读到旧的 .10 和 .11。只推进应用时钟无法模拟底层解析器也经过十秒。测试改为每次实际刷新新建独立 Resolver，固定指向临时回环端口。生产环境应权衡解析器创建成本，若复用则要单独测其缓存期限。
- 用独立解析器但尚未合并请求时，冷启动的并发调用取得了不同批次的地址。合并后使用[权威应答夹具](verify.py)记录 UDP 查询次数，区分应用调用数和实际查询数。

按页首安装依赖，在仓库根执行以下命令。2026-12-27，macOS 26.5 arm64、Node.js 22.16.0、Python 3.13.7、dnslib 0.9.26，三次均通过。

~~~sh
python3 -B labs/node-dns-stock-ttl/verify.py
~~~

    burst=8 cold=shared expiry=shared zero=refetched SERVFAIL=8 recovered=1
    real TTL=1s next burst=8 address=192.0.2.41

stock 共三次查询，分别是冷启动、测试时钟到十秒、零 TTL 后重查。retry 共两次，第一次八个调用都收到 ESERVFAIL，第二次成功。并行的 missing 单独一次得到 ENOTFOUND。live 使用真实单调时钟，首次拿到 .40，等待 1150 毫秒后八个调用都拿到 .41，合计两次查询。测试仅解析地址，不向这些地址发业务请求。未测跨进程合并、连接池换址或真实集群。

[Node.js 22.16 DNS 示例](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/dns.md) · [解析器 TTL 实现](https://raw.githubusercontent.com/nodejs/node/v22.16.0/lib/internal/dns/promises.js) · [dnslib 服务端](https://raw.githubusercontent.com/paulc/dnslib/0.9.26/dnslib/server.py)
