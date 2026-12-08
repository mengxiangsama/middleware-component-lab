# HTTPX 进程代理：同样 HTTP 200，先弄清请求实际到了哪

## 这个组件在项目中解决什么问题

仓库服务上线后，发货查询总是 200，但读不到真实 6 件。应用进程可能从启动环境继承代理，而测试代码只检查状态码。需要区分实际命中的网络路径和它返回的业务字段。

## 怎么使用

1. 查看部署明确授权的 HTTP_PROXY、HTTPS_PROXY、ALL_PROXY 和 NO_PROXY，不打印代理凭据。HTTPX 默认信任进程环境，客户端会在构造时读取；改测试环境后要新建客户端，不使用旧的连接池推断生效。
2. 对仅在本机的合成联调环境，按测试边界把回环主机列入 NO_PROXY，或者构造不继承环境的隔离客户端。生产应遵循组织代理、证书和出站规则；`trust_env=False` 也可能改变环境中的证书设置，不是通用线上修复。
3. 核对真正的源端收到的请求以及业务响应。示例的第二个回环监听器只用于计数和返回测试标记，不会转发，也不连接外部主机。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/httpx-warehouse-proxy-environment/requirements.txt
.venv/bin/python -B labs/httpx-warehouse-proxy-environment/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / HTTPX 0.28.1 实测：三个状态码均 200，继承合成代理时仅代理收到了绝对 URL、真正仓库请求数仍 0；设置合成 NO_PROXY 或使用不继承环境的合成客户端后，源站合计收到 2 次，均返回 6 件。只测试回环 HTTP 请求路由，未验证 HTTPS/SOCKS、代理连接生产服务或鉴权。

[HTTPX 环境变量](https://www.python-httpx.org/environment_variables/) · [上游代理测试](https://github.com/encode/httpx/blob/0.28.1/tests/client/test_proxies.py)
