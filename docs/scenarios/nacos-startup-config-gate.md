# Nacos 地址打印正确，订单服务为何还在用本地配置？

**建议**：把 Nacos 服务地址、远端配置读取和最终关键设置分开核对。对订单服务需要的 Data ID、版本和内容做门禁，再检查绑定后的数据源、缓存与来源。远端有正确版本但最后用了本地覆盖，仍不能默认放行。明确批准的覆盖应同时限定来源和目标。

| 路线 | 何时选 | 验证 |
| --- | --- | --- |
| 真 Nacos 读取＋Spring 绑定校验 | 关键依赖不能默默降级到本地，应用启动前需拒绝配置不符 | [依赖、运行与结果](../../labs/nacos-startup-config-gate/README.md) · [启动脚本](../../labs/nacos-startup-config-gate/verify.sh) · [绑定门禁](../../labs/nacos-startup-config-gate/Gate.java) |
| 应用运行时仍需换活动文案 | 不同问题：保证新旧版本一致，变更通过校验后替换 | [活动文案热更新](localized-promotion-template.md#nacos-listener)；不能代替启动配置来源校验 |

本例通过 Nacos 3.3.1 回环 HTTP 读真实配置，使用 Spring Boot 4.0.9 Binder；错 Data ID、远端正确但本地遮蔽、审批备用目标各有独立结果。真实 SCA 导入语义、服务发现与就绪探针未联调。

<a id="orders-readiness"></a>

## 进程已经监听，但配置还没验过，能不能接订单？

**不能。** 端口打开只说明进程活着，不说明已拿到正确的 Nacos 配置。需要保留进程供诊断时，把接流量状态默认设为拒绝，正确 Data ID、修订号、关键绑定及来源都通过，且 Spring 上下文完成初始化后，再标记就绪。若不需要留诊断入口，上面的立即退出也合理，但要区分持续错误配置与偶发远端故障，避免只靠重复重启。

1. 将 [Spring Boot Availability](../../labs/nacos-startup-config-gate/OrdersReadiness.java) 接到应用启动门禁。实验的 `/livez` 仅证明本进程能应答；`/readyz` 与订单入口共同读取同一个放行状态。配置和初始化未通过时，两处都返回 503，防止旧路由或直连把请求送入业务逻辑。返回内容不要写内网地址或凭据。
2. 在 Kubernetes/ACK 可把 readinessProbe 指向实际接流量端口的 `/readyz`，不要拿仅检查存活的路径当就绪。若要配置 livenessProbe，用独立 `/livez`，不要仅因配置待确认就触发进程重启。服务器 HTTP 启动后默认拒绝；同步失败时保留诊断状态并修复配置后重新部署。样例没有运行时重读机制。

```sh
sh labs/nacos-startup-config-gate/verify.sh --readiness
```

[实测步骤与 HTTP 结果](../../labs/nacos-startup-config-gate/README.md#orders-readiness) · [验证脚本](../../labs/nacos-startup-config-gate/verify_readiness.sh) · [Kubernetes 官方探针说明](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)。实测 Nacos 3.3.1、Spring Boot 4.0.9 Binder 与 Availability、JDK 21 回环 HTTP。使用自定义 HTTP 路由，不是 Actuator 暴露测试；未联调真实 Pod、Service、Nacos 注册、SCA 自动导入、数据库或 Redis 连通。
