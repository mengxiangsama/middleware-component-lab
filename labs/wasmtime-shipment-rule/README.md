# Wasmtime 给仓库报价规则设置执行预算

## 在项目中解决什么问题

仓库服务希望把承运商报价规则和主服务分开升级。Python 宿主可以用 Wasmtime 加载一段 WebAssembly 规则，根据包裹数计算费用，并为每次报价单独分配 fuel 执行预算。某次计算用完预算时会返回 trap，后续请求仍可以使用同一个已编译模块。[Wasmtime 执行中断](https://docs.wasmtime.dev/examples-interrupting-wasm.html)

## 怎么接入

1. 将规则编译为 Wasm，约定一个明确的导出入口。本例使用 [quote.wat](quote.wat) 描述合成报价规则，入口 `quote_cents` 接收包裹数，按 500 分起价加每件 35 分计算。模块导入表为空。[WebAssembly 文本格式](https://webassembly.github.io/spec/core/text/index.html)
2. Python 宿主用 `Config.consume_fuel = True` 创建引擎，编译并复用 `Module`。每次请求新建 `Store`，调用 `set_fuel(...)` 分配预算，再实例化模块并调用导出函数。fuel 衡量 Wasm 引擎中的执行量。[Wasmtime Python API](https://bytecodealliance.github.io/wasmtime-py/)
3. 调用方处理 `TrapCode.OUT_OF_FUEL`，可以按业务约定返回本次报价失败。下一次报价使用新的 `Store` 和自己的预算。[Fuel 示例](https://docs.wasmtime.dev/examples-interrupting-wasm.html)

## 怎么运行和验证

使用 Python 3.9 及以上版本。在 Python 虚拟环境中，从仓库根目录运行。

```sh
python3 -m pip install -r labs/wasmtime-shipment-rule/requirements.txt
python3 -B labs/wasmtime-shipment-rule/verify.py
```

[验证脚本](verify.py)复用一个编译后的模块，对下列每次调用分别创建 `Store`。

| 调用 | 核对结果 |
| --- | --- |
| 3 件包裹，500 fuel | 返回 605 分，剩余 457 fuel |
| 1,000 件包裹，500 fuel | 返回 `OUT_OF_FUEL` |
| 上次超限后重新查询 3 件，500 fuel | 返回 605 分，剩余 457 fuel |
| 1,000 件包裹，100,000 fuel | 返回 35,500 分，剩余 87,993 fuel |

在 macOS ARM64、Python 3.13.7 和 Wasmtime Python 51.0.0 上实测通过。[Wasmtime 51.0.0](https://pypi.org/project/wasmtime/51.0.0/)
