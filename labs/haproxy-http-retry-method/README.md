# HAProxy：可以重试库存查询，别自动重放已经可能写入的订单

## 解决什么问题，怎么使用

预留库存 POST 到达服务端，业务已写入，但服务随后返回 503。若反向代理按相同规则重试所有方法，原请求可能被重新执行，客户端却看到 200。给可安全重试的查询保留策略，禁止此写入路径的 HTTP 层重放，同时在业务端用稳定请求 ID 做幂等。

需要 Linux、Python 3.12、Git 和 C 编译工具（make、gcc）。在仓库根目录运行：

```sh
sh labs/haproxy-http-retry-method/verify.sh
```

脚本从官方 tag 构建 HAProxy 3.2.0，转发到真实本机 HTTP 服务。资源都在独立临时目录，不需 Docker。

## 在哪里接入

1. 对可重试读取按业务考虑配置 `retries 1`、`retry-on 503` 与明确超时。测试使用小载荷和 HTTP 缓冲以控制可重放条件；不同载荷和连接层故障另测。
2. 配置 `http-request disable-l7-retry if METH_POST`，本例只放 GET 查询、POST 写入。线上需按实际接口为所有不宜重试的写路径设条件，不能仅凭方法名假定行为；同时检查上游 SDK、客户端和其他代理的重试规则。
3. 503 仍不证明业务未执行。客户端拿不准时查询或重试同一个已定义的业务请求 ID，并由服务端返回已保存的结果。[库存回执例](../jdk-http-h2-reservation-replay/README.md)说明为何不能只看最终状态。

## 如何核对

| 代理策略 | 一次小 POST 的响应／实际写次数 | 一次 GET |
| --- | --- | --- |
| 只设 retry-on 503 | HTTP 200，后端写两次 | HTTP 200，后端读两次 |
| 禁止 POST 的 L7 重试 | HTTP 503，后端只写一次 | HTTP 200，后端仍读两次 |

后端用列表记录合成写入；没有实际订单数据库。实验验证 503 状态触发的同一代理重试，不证明客户端重试、网络挂断、跨节点或支付请求安全。

[HAProxy 3.2 retry-on](https://docs.haproxy.org/3.2/configuration.html#4-retry-on) · [disable-l7-retry](https://docs.haproxy.org/3.2/configuration.html#http-request%20disable-l7-retry) · [HAProxy v3.2.0 源码](https://github.com/haproxy/haproxy/tree/v3.2.0)
