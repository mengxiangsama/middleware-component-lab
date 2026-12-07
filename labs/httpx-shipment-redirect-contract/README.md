# HTTPX：运单提交遇到 302 或 307 时核对实际请求

**解决什么问题**：面单服务改了入口地址，提交的 POST 收到重定向。客户端最后显示成功，不代表第二个地址真的收到了运单正文。另一种风险是授权头没有转发，但正文仍发给了另一个地址。

**怎么使用**：写请求用 HTTPX 默认的 `follow_redirects=False`，把 3xx 当作待核查结果，不当成提交成功。在接入配置中核对目标协议、主机和端口；确认对方迁移约定、幂等和最终应答后，用已核对的新入口提交。不要用自动跟随代替确认。

## 运行验证

需要 Python 3 与 HTTPX 0.28.1。可用独立虚拟环境，退出命令块后只清理该次创建的目录：

```bash
(
  envdir=$(mktemp -d)
  trap 'rm -rf -- "$envdir"' EXIT
  python3 -m venv "$envdir"
  "$envdir/bin/python" -m pip install --no-cache-dir 'httpx==0.28.1' 'httpcore==1.0.9'
  "$envdir/bin/python" -B labs/httpx-shipment-redirect-contract/verify.py
)
```

示例运行两个本机 HTTP 服务，第二个地址使用不同端口，因此是不同源，不使用真实凭据。入口接收同一份带运单号的测试 JSON，由服务端记录实际到达的下一跳方法、正文、授权头。

| 场景 | 入口回包 | 另一跳实际收到 |
| --- | --- | --- |
| 不跟随（默认） | 307 原样返回 | 没有第二次请求。 |
| 跟随同源 302 | 最终 204 | `GET`，正文为空。 |
| 跟随同源 307 | 最终 204 | `POST`，保留正文与测试授权头。 |
| 跟随异源 307 | 最终 204 | `POST`，保留正文，但不带测试授权头。 |

## 接到哪里

在调用承运商提交接口的 HTTP 客户端处明确保留不跟随策略。若怀疑首个服务已接收请求，再发前先用稳定的业务 ID 查询或去重。服务端确认的面单号和请求记录才是成功证据。即使 HTTPX 去掉了 `Authorization`，也不要依赖它阻止运单正文发送到其他源。

这里只验证 HTTPX 0.28.1 在回环 HTTP 下的 302/307、同源和异源行为；不涉及外网提交、TLS、代理或各承运商的业务受理协议。 [HTTPX 重定向说明](https://www.python-httpx.org/compatibility/#redirects) · [HTTPX 0.28.1 源码](https://github.com/encode/httpx/blob/0.28.1/httpx/_client.py) · [RFC 9110 重定向](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.4)
