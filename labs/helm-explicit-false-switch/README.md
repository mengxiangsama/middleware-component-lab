# Helm：关掉仓库扫码时，不要让模板默认值把它重新打开

**解决什么问题：** 维护期间覆盖文件设置 `scanner.enabled: false`，Chart 的类型校验能通过，但模板如果用 `default true`，仍可能把发布给应用的开关渲染成 true。会出现 values 看着关了、最后清单却开着的问题。

**怎么使用：** 把默认值放在 Chart 的 `values.yaml` 并在 Schema 约束布尔类型，模板直接渲染 `{{ .Values.scanner.enabled | quote }}` 给需要字符串的 ConfigMap。Helm 的 `default` 会把布尔 false 当空值，不适合这个布尔覆盖场景。每次验证看最终渲染结果，不只执行 lint。

```sh
helm template scan labs/helm-explicit-false-switch/chart -f labs/helm-explicit-false-switch/values-closed.yaml
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/helm-explicit-false-switch/requirements.txt
.venv/bin/python -B labs/helm-explicit-false-switch/verify.py
```

| 输入 | 错误默认实现 | 正确模板 |
| --- | --- | --- |
| 默认开关 | true | true |
| 覆盖文件或 `--set scanner.enabled=false` | true | false |
| `--set-string scanner.enabled=false` | Schema 拒绝 | Schema 拒绝 |

Linux / Helm 4.3.2 / Python 3.12.16 / PyYAML 6.0.3 实测。两列用于对照，实际配置只消费 `SCAN_ENABLED`。这是本地渲染，不部署、不连接集群，也不验证应用是否正确解析环境变量。

[Helm default 对空值的处理](https://helm.sh/docs/chart_template_guide/function_list/#default) · [values 覆盖顺序](https://helm.sh/docs/chart_template_guide/values_files/) · [Helm 4.3.2 发布](https://github.com/helm/helm/releases/tag/v4.3.2)
