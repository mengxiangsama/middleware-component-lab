# CUE 在发货服务发布前检查数据库连接预算

发货服务从 6 个副本扩到 10 个时，每个 Pod 的 HikariCP 仍可打开 12 个连接。单独看副本数和连接池上限都合法，合计却可能超过数据库给该服务的 100 个连接。用 CUE 在配置评审和 CI 中计算连接上限，可以在渲染部署清单之前拦截这个配置。

| 组件或字段 | 在项目中的分工 |
| --- | --- |
| CUE | 校验 3 个输入都是至少为 1 的整数，计算 `plannedConnections = replicas × poolMaxPerReplica`，要求结果不大于连接预算。 |
| Kubernetes `Deployment` | 将环境文件的 `replicas` 绑定到 `spec.replicas`，确定静态部署的目标副本数。 |
| Spring Boot 与 HikariCP | 将 `poolMaxPerReplica` 绑定到 `spring.datasource.hikari.maximum-pool-size`，限制单个应用实例的池大小。 |
| `databaseConnectionBudget` | 数据库分配给发货服务可用的连接数，作为评审输入。 |

## 接入步骤

1. 让 CI 读取本次发布最终生效的环境值文件。把文件中的 `replicas` 与 `poolMaxPerReplica` 同时用于 CUE 检查和部署模板。预算字段填写数据库为该服务预留的额度。[CUE 约束](budget.cue)
2. 在 Helm 或其他部署工具渲染前执行 `cue vet -c`。命令失败就停止当前发布。已有 Helm Schema 可以继续检查值文件字段格式，Kustomize 和 kubeconform 继续负责生成与检查 Kubernetes 清单。[Helm 值文件校验](../helm-values-schema/README.md) · [Kustomize 清单校验](../kustomize-overlays/README.md)
3. 渲染时把 `replicas` 写入 Deployment，把池上限写入 Spring Boot 应用配置。例如 Helm 模板可将池上限作为字符串写进 Pod 的 `SPRING_DATASOURCE_HIKARI_MAXIMUMPOOLSIZE` 环境变量。确认渲染和部署命令使用已校验的那份生效值。[Spring Boot Hikari 配置](https://docs.spring.io/spring-boot/how-to/data-access.html) · [环境变量绑定](https://docs.spring.io/spring-boot/reference/features/external-config.html#features.external-config.typesafe-configuration-properties.relaxed-binding.environment-variables)

```sh
lab=labs/cue-database-budget
cue vet -c "$lab/budget.cue" "$lab/fixtures/production.yaml"
cue export "$lab/budget.cue" "$lab/fixtures/production.yaml" -e plannedConnections
```

第一条命令成功时不输出内容。第二条输出 CUE 计算的 `72`。

## 运行与验证

安装 CUE v0.18.0。从官方发行页下载对应系统的归档。下面是 macOS ARM64 的下载与 SHA-256 校验命令，在存放工具的目录执行。[官方发行版](https://github.com/cue-lang/cue/releases/tag/v0.18.0) · [官方资产摘要](https://github.com/cue-lang/cue/releases/expanded_assets/v0.18.0)

```sh
release=https://github.com/cue-lang/cue/releases/download/v0.18.0
archive=cue_v0.18.0_darwin_arm64.tar.gz
curl -fLO "$release/$archive" &&
printf '%s  %s\n' 9f8959a8a8bee82db08facd890b138f285c0b850b8b18125086761c0fded58a5 "$archive" |
  shasum -a 256 -c - &&
tar -xzf "$archive" &&
./cue version
```

从仓库根目录运行。已将 `cue` 加入 `PATH` 时可省略 `CUE_BIN`。

```sh
CUE_BIN=/path/to/cue sh labs/cue-database-budget/verify.sh
```

2026-12-03 在 macOS ARM64 上用 CUE v0.18.0 实测。脚本逐个校验 YAML，核对通过时的计算值与拒绝时的字段诊断。本实验全部在本机完成。

| 配置 | 实测结果 |
| --- | --- |
| [当前生产值](fixtures/production.yaml) | 6 × 12 = 72，预算 100，通过。 |
| [直接扩容](fixtures/oversubscribed.yaml) | 10 × 12 = 120，拒绝。定位到 `plannedConnections` 超过上界 100。 |
| [降低单副本池上限后重新校验](fixtures/resized.yaml) | 保留 10 个副本，10 × 10 = 100，等于预算，通过。 |
| [非法下界](fixtures/invalid-minimum.yaml) | 3 个字段都为 0，分别报告低于 1。 |

这里的计算覆盖一个静态副本组的配置上限。启用 HPA 或滚动更新时，要把最大副本数、额外 Pod 和尚未退出的 Pod 纳入连接估算。共享同一数据库额度的其他服务和连接池也需要计入。[Kubernetes Deployment 滚动更新](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#rolling-update-deployment) · [HPA 配置](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/)

## 官方资料

- [用 CUE 校验 YAML](https://cuelang.org/docs/howto/validate-yaml-using-cue/) · [`cue vet` 命令](https://cuelang.org/docs/reference/command/cue-help-vet/)
