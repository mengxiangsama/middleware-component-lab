# Pydantic Settings 校验发货 Worker 的启动配置

本地与容器部署可以共用同一个 Python 发货 Worker。开发环境把队列和轮询参数放在 dotenv 文件，容器用环境变量覆盖目标队列和批次大小，凭据由部署平台挂载为文件。Worker 在开始拉取任务前集中读取并校验配置。

| 组件 | 在项目中的用法 |
| --- | --- |
| Pydantic | 将字符串转换成带边界的整数，校验批次大小和轮询间隔。用 `SecretStr` 遮盖模型的默认凭据输出。 |
| Pydantic Settings | 从环境变量、dotenv 和挂载目录读取同一套配置。用 `SHIP_` 作为前缀，`__` 分隔嵌套字段。 |
| 发货 Worker | 启动时创建 [WorkerSettings](worker_settings.py)，将队列和轮询参数传给消费循环，凭据只交给需要鉴权的客户端。 |

## 接入步骤

1. 安装 [依赖](requirements.txt)，在 `BaseSettings` 中声明 `queue`、嵌套的 `poller` 以及必填的 `access_token`。在本例中批次大小范围为 1 到 500，轮询间隔为 1 到 120 秒。
2. 本地使用专用 dotenv 文件，将 `SHIP_QUEUE`、`SHIP_POLLER__BATCH_SIZE` 和 `SHIP_POLLER__POLL_SECONDS` 放进去。部署环境通过同名环境变量覆盖需要改的字段。示例调用没有传入显式字段参数，读取顺序为环境变量、dotenv、挂载文件、模型默认值。
3. 将凭据挂载为 `SHIP_ACCESS_TOKEN` 文件，用 `_secrets_dir` 指定目录，用 `_env_file` 指定本地配置路径。只有创建鉴权客户端时才调用 `get_secret_value()`。
4. 启动时如果收到 `ValidationError`，可以记录字段位置和错误类型，并中止启动。错误位置可通过 `errors(include_input=False)` 提取。

## 运行与验证

需要 Python 3.11 或更高版本。从仓库根目录执行。

```sh
cd labs/pydantic-settings-shipment-worker
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest -v test_worker_settings
```

[测试](test_worker_settings.py) 在临时目录创建 dotenv 和示例挂载文件，运行完自动回收。

| 场景 | 实测结果 |
| --- | --- |
| 只读本地配置 | 队列为 `shipment-dev`，批次 20，间隔 8 秒。 |
| 环境变量覆盖两个字段 | 队列变为 `shipment-east`，批次变为 50，间隔仍来自 dotenv，为 8 秒。凭据从挂载文件读取，默认 JSON 输出遮盖其值。 |
| 环境变量把批次设为 0 | 在 `poller.batch_size` 收到 `greater_than_equal`，启动校验失败。 |
| 缺少挂载凭据文件 | 在 `access_token` 收到 `missing`，启动校验失败。 |

## 官方资料

- [Pydantic Settings 配置来源与优先级](https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/#field-value-priority)
- [Pydantic Settings GitHub](https://github.com/pydantic/pydantic-settings)
- [Pydantic SecretStr](https://pydantic.dev/docs/validation/latest/api/types/#pydantic.types.SecretStr)
