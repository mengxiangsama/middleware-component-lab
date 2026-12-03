# uv + HTTPX 为库存 Worker 区分开发与运行依赖

## 在项目中解决什么问题

Python 库存 Worker 用 HTTPX 调库存接口，CI 用 pytest 检查解析结果。开发、CI 和部署使用同一份锁文件可以固定解析后的依赖版本，部署时只同步运行所需的依赖。升级依赖约束却忘记提交新锁文件时，CI 可以直接给出失败结果。

## 怎么一起用

1. 在 [pyproject.toml](pyproject.toml) 将 HTTPX 放进项目依赖，把 pytest 放进 `[dependency-groups].dev`。本例 [Worker](worker.py) 使用同一个 HTTPX 调用入口，[测试](test_worker.py) 用 HTTPX MockTransport 返回固定库存。
2. 在项目目录运行 `uv lock`，将生成的 [uv.lock](uv.lock) 随代码提交。CI 运行 `uv lock --check` 检查锁文件，再用 `uv sync --locked` 同步默认开发组。
3. 部署阶段在新的环境使用 `uv sync --locked --no-dev`。当环境已同步，启动流程可用 `uv run --no-sync` 启动 Worker，避免该命令在运行前重新同步依赖。

## 运行与验证

准备 Python 3.13 和 uv，从仓库根目录执行。

```bash
python3 -B labs/uv-warehouse-dependency-groups/verify.py
```

[验证程序](verify.py)在临时目录复制项目，实际调用 uv 创建两个独立环境，完成后删除。首次同步可从 PyPI 下载锁文件指定的包。

| 验证 | 实测结果 |
| --- | --- |
| 开发环境按锁文件同步并运行 pytest | 1 项通过，测试库存为 17 |
| 运行环境按锁文件同步且取消开发组 | Worker 能加载 HTTPX 0.29.0，环境中没有 pytest |
| 只修改 HTTPX 依赖下界，保留锁文件 | `uv lock --check` 拒绝继续，锁文件字节保持一致 |

使用 Python 3.13.7 和 uv 0.13.12 实测。

[uv 项目锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/) · [依赖组](https://docs.astral.sh/uv/concepts/projects/dependencies/#dependency-groups) · [uv 0.13.12](https://github.com/astral-sh/uv/releases/tag/0.13.12)
