# Alertmanager：只在明确同仓时抑制次生告警

**解决什么问题：**某个仓的承运链路断了，可以抑制同仓的打包积压通知，避免重复叫人。但两个告警都没带仓库标签时，Alertmanager 的 `equal: [warehouse]` 会把两边的空值视为相等，导致本不该消失的积压通知也被抑制。

**怎么使用：**在 `inhibit_rules` 同时限制源和目标的告警名称，并分别增加 `warehouse=~".+"`。加入 `equal: [warehouse]` 做同仓比较。真正使用前在规则端填合法仓库标签；缺标签的目标仍应进入能看到它的通知路由，并提醒修数据。非空匹配不证明仓库名存在。

1. 准备 Python 3.12 和 [Alertmanager 0.35.0](https://github.com/prometheus/alertmanager/releases/tag/v0.35.0) 的 `alertmanager`、`amtool`（按对应平台的 SHA-256 核对下载）。[alertmanager.yml](alertmanager.yml) 中演练 webhook 端口由脚本填入。
2. 根目录运行 `python3 -B labs/alertmanager-warehouse-inhibition/verify.py /absolute/path/to/alertmanager /absolute/path/to/amtool`。脚本先核对两套配置，随后分别启动一个回环 Alertmanager。先提交源，再提交目标；API 检查 `inhibitedBy` 是否指向预期源，并核对回环 Webhook 实际收到的实例。
3. 只配 equal：有东仓断链与无仓库的断链时，东仓、标签缺失和标签为空的积压都被抑制，只通知西仓。加两侧非空条件：只有东仓被抑制，西仓及两条无仓库范围的积压仍通知。

Debian 13 / Python 3.12.16 / Alertmanager 0.35.0（官方 8cf67a8），仅合成告警、两次独立进程和本地 HTTP。验证源已经存在时的有限观察窗口，不保证同时到达时通知一定被抑制，不测 Prometheus 规则采集、HA、值班服务或恢复通知。

[Alertmanager inhibit_rule 官方说明](https://prometheus.io/docs/alerting/latest/configuration/#inhibit_rule) · [Alerts API](https://prometheus.io/docs/alerting/latest/alerts_api/) · [v0.35.0 抑制实现](https://github.com/prometheus/alertmanager/blob/v0.35.0/inhibit/inhibit.go)
