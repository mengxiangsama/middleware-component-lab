# HikariCP 软驱逐：让借出的库存连接先结束事务

## 解决什么问题，怎么使用

库存服务需要更换池里的物理连接，但一条事务已把 7 件更新为 5 件，尚未提交。软驱逐允许已借出的连接完成工作，归还后不再复用；空闲连接则可以先回收。本例不改连接配置或凭据，只验证软驱逐时的生命周期。

需要 JDK 21、curl 和 Maven Central。用 HikariCP 6.3.3、H2 2.3.232 的真实连接池和临时内存库：

```sh
sh labs/hikaricp-soft-evict-stock/verify.sh
```

## 接入步骤

1. 仅在确需退役物理连接时，经已初始化的 `HikariDataSource.getHikariPoolMXBean().softEvictConnections()` 执行。应用不用为此向公网打开 JMX。
2. 已借出的连接留给原调用提交或回滚，随后关闭逻辑连接归还连接池。软驱逐不是强制中止，也不会让池容量突然增加。
3. 归还后查后续实际会话是否已换新。若目的是应对数据库变更，另行验证新连接使用的是新配置，以及旧凭据或旧节点何时可以撤销；不能依赖软驱逐本身传播配置。
4. 真实切换注意新建连接高峰、正在运行的长事务和各实例执行顺序，避免同一时刻让整个服务大量建连。

## 如何核对

池容量设为 1，旧连接更新后继续在同一个 H2 会话读取本事务的 5；独立读连接仍只看到 7。软驱逐后尝试再借连接，等到超时而不是挤掉旧会话。旧借用者提交后独立连接看到 5，归还再借得到不同会话；对已空闲的第二个会话再软驱逐，第三个会话也不同。未验证生产凭据轮换、网络连接或并发建连压力。

[HikariCP 6.3.3 Pool MXBean](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-6.3.3/src/main/java/com/zaxxer/hikari/HikariPoolMXBean.java) · [JMX 运行管理](https://github.com/brettwooldridge/HikariCP/wiki/MBean-%28JMX%29-Monitoring-and-Management)
