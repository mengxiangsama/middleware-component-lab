# HAProxy：库存请求的 503 是没进后端，还是在后端卡住？

**解决什么问题？** 活动期间库存服务只容纳有限的并发。代理排队超时与已经拿到名额、后端迟迟不发响应，是不同阶段。不能只看一个超时数字、就认定库存服务执行了这次请求。

**怎么使用？** 用 HAProxy 的 `timeout queue` 限定等待后端名额的时间，用 `timeout server` 限定服务端空闲等待。结合代理日志和源站收请求计数核对阶段。在本例的单节点配置里，队列到期是 503，后端收到请求却不返回头部是 504。

## 场景与配置

库存服务的第一个请求占用唯一名额，第二个在队列里等。后端确认第一条已到才发第二条，这样能验出 503 是否在源站出现过。第一条释放后，再发第三条确保进了库存服务，但故意让它不返回响应头。最后请求正常查到 2 件。

```haproxy
defaults
    mode http
    timeout connect 800ms
    timeout queue 500ms
    timeout server 2500ms
    timeout client 6s
    retries 0

backend inventory
    http-reuse never
    server lab 127.0.0.1:18081 maxconn 1
```

完整的监听端口由 [verify.py](verify.py) 动态分配。真实项目选择不同容量和期限；`timeout server` 不等于所有请求固定的总预算。出现 503 也不自动证明“业务没执行”，需用请求 ID、代理阶段和服务日志核对，特别是有重试或其他代理时。

## 运行示例

需 Linux、Python 3、Git、make、C 编译器。脚本构建官方 HAProxy 3.2.0，起一个回环库存源站和一个独立代理，无 Docker。

```sh
JOBS=8 sh labs/haproxy-inventory-queue-budget/verify.sh
```

| 对照 | 客户端 | 源站 |
| --- | --- | --- |
| 第一个请求仍占住名额 | 后来的请求约 0.5 秒返回 503 | 只有第一条到达 |
| 空闲时发一条慢请求 | 已进后端，约 2.5 秒返回 504 | 新请求确实到达 |
| 故障释放后 | 200，库存 2 | 收到恢复后的查询 |

仅验证该代理配置、单实例、两个超时阶段、只读合成请求；不推断生产重试或业务写入结果。

参见 [HAProxy timeout queue](https://docs.haproxy.org/3.2/configuration.html#4-timeout%20queue)、[timeout server](https://docs.haproxy.org/3.2/configuration.html#4-timeout%20server)、[v3.2.0 源码](https://github.com/haproxy/haproxy/tree/v3.2.0)。
