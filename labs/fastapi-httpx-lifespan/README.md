# FastAPI + HTTPX：复用仓库服务的 HTTP 连接

客服逐笔查询包裹状态时，FastAPI 每收到一条请求就调用一次仓库服务。把 HTTPX 客户端交给 FastAPI 的 `lifespan` 管理，可以让同一个应用进程里的请求共享连接池，并在应用停机时关闭池里的连接。

## 接入

1. 在应用工厂 `create_app(warehouse_url)` 传入仓库服务的基础地址。将 `lifespan` 交给 `FastAPI(lifespan=lifespan)`。
2. 启动时创建一个 `httpx.AsyncClient`，设置超时与连接数上限，再把客户端放入 `app.state.warehouse`。HTTPX 首次发请求时建立连接。
3. 路由从应用状态取得同一个客户端，将包裹编号作为查询参数传给仓库服务。示例将下游 HTTP 调用失败映射成对外的 HTTP 502。
4. 停机时退出 `async with httpx.AsyncClient(...)`，由 HTTPX 关闭客户端和连接池。多 worker 部署时，每个 worker 各自创建、使用和关闭自己的池。

实现见 [app.py](app.py)，应用请求与仓库端的验证见 [test_lifespan.py](test_lifespan.py)。

## 本地验证

实测使用 Python 3.13.7、FastAPI 0.165.0、HTTPX 0.29.0 和 asgi-lifespan 2.1.0。测试用 ASGI 调用 FastAPI，用回环地址上的真实 TCP 连接访问临时 HTTP/1.1 仓库服务。仓库端的随机端口由系统分配。

```bash
cd labs/fastapi-httpx-lifespan
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -r requirements.txt
.venv/bin/python -B -m unittest -v
```

| 检查 | 实测结果 |
| --- | --- |
| 启动并查询两个包裹 | `parcel-101` 和 `parcel-102` 均返回 HTTP 200，状态分别为 `packed` 和 `dispatched` |
| 仓库返回 HTTP 503 | 对 `parcel-103` 的查询返回 HTTP 502 |
| 复用连接 | 仓库观察到三次请求都来自同一个客户端地址和端口，路由使用同一个 HTTPX 客户端 |
| 应用停机 | `AsyncClient.is_closed` 为真，仓库端也观察到该连接关闭 |

## 官方参考

- [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/)
- [HTTPX Async Support](https://www.python-httpx.org/async/)
- [HTTPX ASGI Transport 与应用生命周期](https://www.python-httpx.org/advanced/transports/#asgi-startup-and-shutdown)
