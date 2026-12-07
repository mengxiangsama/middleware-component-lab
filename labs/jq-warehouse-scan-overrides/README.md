# jq 合并仓区开关：显式关闭不等于未配置

**解决什么问题？** 车队默认发货扫码已启用，但东仓因设备换新显式关闭。配置发布脚本如果用 `东仓开关 // 默认开关`，jq 会把左边的 `false` 也当作需要替代，东仓被意外重新打开。

**怎么用？** 用 `has("scan_enabled")` 区分字段不存在和字段存在。缺失才继承；显式布尔值直接采用；显式 `null`、字符串等当作配置错误。在整体校验结束前不输出可供发布的半套配置。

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
