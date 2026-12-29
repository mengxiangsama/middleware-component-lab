# jq 合并仓区开关：显式关闭不等于未配置

**解决什么问题？** 车队默认发货扫码已启用，但东仓因设备换新显式关闭。配置发布脚本如果用 `东仓开关 // 默认开关`，jq 会把左边的 `false` 也当作需要替代，东仓被意外重新打开。

**怎么用？** 用 `has("scan_enabled")` 区分字段不存在和字段存在。缺失才继承；显式布尔值直接采用；显式 `null`、字符串等当作配置错误。在整体校验结束前不输出可供发布的半套配置。

原始 JSON 可能拼错字段或写入重复键时，直接走[严格预检](#guard)。下面的基础过滤器假定字段名和仓区清单已由上游核对。

## 最小接入

1. 基础配置提供全局布尔值 `default_scan`，`warehouses` 列出非空、唯一的仓区 ID 和可选的布尔覆盖。
2. 把渲染步骤接在发布之前。需要把单份配置文件传给 [resolve.jq](resolve.jq)：

   ```sh
   jq -e -s -f labs/jq-warehouse-scan-overrides/resolve.jq config.json
   ```

3. 输出每仓生效值与来源 `override/default`，让预览明确显示走哪条规则。非零退出视为发布失败，不能以旧结果当新的。如果业务定义 `null` 表示「恢复继承」，要显式写出这个分支并增补测试，不用 `//` 误吞 `false`。

## 验证

依赖 jq 1.7 和 Python 3.8+，无需其他库：

```sh
python3 -B labs/jq-warehouse-scan-overrides/verify.py
```

全局开启且东仓明确关闭时，错误的 `//` 得三仓全开；正确渲染东仓关闭、西仓继承开启、北仓按覆盖开启。全局关闭时西仓继承关闭，北仓仍按覆盖开启。显式空值、字符串、数字、坏 JSON、缺默认值、重复仓区及多份输入均无可发布输出。验证范围只到本机结构化渲染和退出码，不启动任何扫码服务或访问部署系统。

参考 [jq 1.7 官方手册](https://jqlang.org/manual/v1.7/) 的 `has` 和替代运算符章节 · [jq 1.7 官方测试](https://github.com/jqlang/jq/blob/jq-1.7/tests/jq.test)。

<a id="guard"></a>
## 东仓停扫后，怎样防止误写字段又继承全局开启？

对于有强制覆盖要求的小型仓区配置，把 [guard.py](guard.py) 放在发布脚本读取原始 UTF-8 JSON 的第一步。示例可信名单 ROSTER 只有 east 和 west，REQUIRED 要求 east 显式指定布尔值，west 可以继承。按部署清单配置这两个集合，不能从待验文件推导。明确传 true 仍允许开启，若设备检修期间严禁启动，还需要独立的设备状态检查。

1. Python 用 [object_pairs_hook](https://docs.python.org/3.13/library/json.html#json.load) 在转成字典前检查每层重名字段，拒绝未知字段、缺仓、多仓、重复仓和缺少必填覆盖。已被其他解析器覆盖的字段无法恢复。
2. 对校验后的同一对象执行 [resolve.jq](resolve.jq) 做布尔类型检查与继承判定。jq 超时、失败或输入错误时整份拒绝。只在成功退出后使用输出，不能直接重定向覆盖生效文件。失败保留上个有效版本，没有有效版就暂停扫码，修正源文件后整批重试。
3. 在仓库根运行，第一条应看到东仓 false、西仓 true。第二条[对照测试](verify_guard.py)复现字段误拼和重复写入的风险。

```sh
echo '{"default_scan":true,"warehouses":[{"id":"east","scan_enabled":false},{"id":"west"}]}' | python3 -B labs/jq-warehouse-scan-overrides/guard.py
python3 -B labs/jq-warehouse-scan-overrides/verify_guard.py
python3 -B labs/jq-warehouse-scan-overrides/verify.py
```

2026-12-29，macOS 26.5 arm64、Python 3.13.7、jq-1.7.1-apple。两轮输出一致：

```text
bare jq: typo and duplicate both enable east
rejected without output: 10
corrected twice: east=false (override), west=true (default)
```

基础过滤器双向默认值回归通过。本次只验证本机候选渲染，未验证配置分发、并发切版或扫码设备。多写者需另行校验基线版本，参见[仓区配置更新](../../docs/scenarios/warehouse-quota-reload.md#guard)。
