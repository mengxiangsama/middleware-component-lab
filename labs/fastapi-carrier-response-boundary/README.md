# FastAPI 响应模型：声明公开字段不等于手写 Response 也经过模型

## 这个组件在项目中解决什么问题

客服查运单只应看到文本运单号、状态和件数，内部拣货标签不属于对外契约。开发为了自定义输出，改成直接返回 JSONResponse 后，OpenAPI 仍显示同样的公开字段，但 HTTP 正文却带上内部测试标签。FastAPI 的响应模型能在默认返回数据的通路过滤和验证，不替直接返回的 Response 自动处理正文。

## 怎么使用

1. 用 Pydantic 定义最小公开模型 `PublicShipment`，在路由上声明 `response_model=PublicShipment`；推荐直接返回普通数据，让 FastAPI 验证并序列化。件数使用严格 int，合法 0 不应被省略。
2. 需要直接构造 Response 时，先用 `PublicShipment.model_validate(data)` 验证，再 `model_dump(mode="json")`，只把公开结果传给 JSONResponse。可以通过注入的 `Response` 参数设置应用响应头并仍返回普通数据，不必为了加头就绕过默认序列化。
3. 契约测试核对实际响应状态和 JSON 字段，不仅看 OpenAPI。此处 `raise_app_exceptions=False` 是为了从测试客户端看到真实 500，不在生产里忽略异常。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/fastapi-carrier-response-boundary/requirements.txt
.venv/bin/python -B labs/fastapi-carrier-response-boundary/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / FastAPI 0.141.1 / Starlette 1.6.0 / Pydantic 2.13.4 / HTTPX 0.28.1 实跑。四个应用的 OpenAPI 都只列公开字段；普通返回、手动验证后再包装两种正文均只含公开字段并保留 0；直接构造 JSONResponse 反例多出合成标签；件数被错误返回为字符串时默认路径给 500。测试经真实 ASGI 应用处理，不监听网络、未接生产或权限系统，不替代访问控制。

[FastAPI Response Model](https://fastapi.tiangolo.com/tutorial/response-model/) · [Return a Response Directly](https://fastapi.tiangolo.com/advanced/response-directly/) · [上游响应模型测试](https://github.com/fastapi/fastapi/blob/master/tests/test_response_model.py)
