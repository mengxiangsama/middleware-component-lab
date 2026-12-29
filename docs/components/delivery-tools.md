# Kubernetes 交付与镜像仓库

以下示例使用测试命名空间和测试项目。开始前确认当前 Kubernetes context、命名空间和镜像仓库地址。

## Picocli

Java 对账管理命令可用 Picocli 组合日期检查与互斥参数组，让脚本明确传入单仓或全仓。运行 [Picocli 发货对账计划](../../labs/picocli-shipment-reconciliation-scope/README.md)，核对计划输出、参数错误和退出码。 [Picocli 互斥选项](https://picocli.info/#_mutually_exclusive_options)

## Java NIO Files

不可变报表需要原子提交完整文件，还要禁止替换已存在的目标。运行 [Java NIO 报表首次发布](../../labs/jdk-nio-first-publisher/README.md)，对照本机原子移动和同文件系统硬链接的竞争结果。

[报表下载跨换版](../scenarios/shipment-export-filter.md#single-download-version)把版本、长度与正文绑定同一 FileChannel。[JDK HTTP 对照](../../labs/jdk-nio-report-snapshot/README.md)。

## GNU Bash

[带退出状态的发货清单比对](../../labs/bash-shipment-process-substitution/README.md)：输出一致也要单独检查进程替换里的导出方；前台暂存后再比对发布。

## JDK ProcessBuilder

阻塞等待之前须安排子进程两路输出的读取或独立重定向。运行 [JDK 发货导出管道](../../labs/jdk-shipment-process-pipes/README.md)，对照不消费、分开重定向和错误合并。

## Python subprocess

Linux 导出脚本可能启动多个进程。给独立任务创建进程组，超时时回收本次助手，只有退出状态成功才交付报表。运行 [Python 发货导出超时](../../labs/python-subprocess-export-timeout/README.md) 核对实际进程和输出文件。

## Git gitattributes

发布 Unix 脚本前校验索引与打包工作区的换行。[实测：相同版本在不同检出中的行尾](../../labs/git-shell-checkout-line-endings/README.md)。

## GNU du

核对文件系统的实际分配量；有多个硬链接时分开看路径与数据。[实测：报表工作区占用](../../labs/gnu-du-report-staging-bytes/README.md)。

## GNU timeout

超时信号后的子进程可能以 0 收尾，状态取决于 preserve-status。[发货报表验收](../../labs/gnu-timeout-shipment-publish-gate/README.md)对照默认状态和业务发布门禁。

## GNU findutils

[发货分片批次门禁](../../labs/findutils-shipment-batch-gate/README.md)使用 NUL 分隔文件名，并核对 find 或子命令失败时仍保留旧报表。

## GNU Make

[Make 输出目录顺序依赖](../../labs/gnu-make-warehouse-stage-order/README.md)实测同目录文件变化不必重建，实际输入更新仍会重做。

依赖时间戳无法证明目标内容完整。[发货报表失败和重试](../../labs/gnu-make-shipment-failed-target/README.md)对照直接写、失败删除与原子发布。

### 把报表与清单作为一个输出组

用 `&:` 将两个同版本制品声明成分组目标，任一缺失时一起生成，最后核对摘要。[实测：发货文件与清单配对](../../labs/gnu-make-shipment-grouped-outputs/README.md)。

## Go Task

仓库报表可用 Taskfile 为入库和出库任务安排同一个输入校验，再让清单等待两份汇总。运行 [Go Task 出入库报表](../../labs/taskfile-warehouse-reports/README.md)，核对共享校验只运行一次和无效输入阻止后续任务。 [Task 依赖与执行](https://taskfile.dev/docs/guide/)

## OpenTofu

重构对账基础设施配置时，可以用 OpenTofu 的 `moved` 块把旧状态地址映射到新地址，并在应用前查看计划变化。运行 [OpenTofu 资源改名](../../labs/opentofu-warehouse-resource-move/README.md)，比较有无迁移声明的计划，以及迁移后的资源 ID。 [OpenTofu 模块重构](https://opentofu.org/docs/language/modules/develop/refactoring/)

## Helm

[实测显式 false 覆盖](../../labs/helm-explicit-false-switch/README.md)：默认值放 values，最终渲染必须保持仓库的真实开关意图。

Helm 用 Chart 定义模板和默认值，以 release 为单位安装、升级和回滚。下面在空目录生成一个示例 Chart，先跑 `lint` 和本地渲染，再安装到测试命名空间。[Helm 快速开始](https://helm.sh/docs/intro/quickstart/) · [Helm 升级选项](https://helm.sh/docs/helm/helm_upgrade/)

```bash
helm create demo
helm lint ./demo
helm template demo ./demo -n helm-lab
helm upgrade --install demo ./demo -n helm-lab --create-namespace --wait --timeout 2m
helm history demo -n helm-lab
```

- **配置与升级**。将测试环境的覆盖项写入 `values-lab.yaml`，渲染和升级时均加 `-f values-lab.yaml`。本地渲染可核对镜像、端口和资源名称，实际 Kubernetes API 与准入检查取决于目标集群。[模板命令](https://helm.sh/docs/helm/helm_template/)
- **故障演练**。安装成功后，在测试环境将 `image.repository` 改为无法拉取的仓库并带 `--wait --timeout 60s` 升级。检查 Pod 事件和 `helm history demo -n helm-lab`。如果历史中健康版本号为 `1`，执行 `helm rollback demo 1 -n helm-lab --wait --timeout 2m`，确认 Pod 恢复就绪且镜像回到预期版本。[历史](https://helm.sh/docs/helm/helm_history/) · [回滚](https://helm.sh/docs/helm/helm_rollback/)
- **CRD 与 Hook**。`crds/` 中的定义在安装时优先注册，已有 CRD 会跳过。CRD 更新和删除需要独立处理。Hook 可以放置 `pre-upgrade` 等 Job，配置 `helm.sh/hook-delete-policy` 或 Job TTL 清理资源。回滚 release 后仍需检查 Hook 执行结果和它写入的外部数据。[CRD](https://helm.sh/docs/chart_best_practices/custom_resource_definitions/) · [Chart Hook](https://helm.sh/docs/topics/charts_hooks/)

### 用 Schema 校验环境覆盖参数

为 Chart 添加 `values.schema.json`，用发布时的环境覆盖文件执行 `helm lint --strict` 和 `helm template`，检查合并后的参数。运行 [Helm Schema 实验](../../labs/helm-values-schema/README.md)，核对合法覆盖后的副本数和 Service 端口，并复现类型错误、端口越界和键名拼错。实验只需要 Helm 4.3.2 和 Shell。

## CUE

发布参数需要同时约束副本数和应用连接池上限时，可用 CUE 计算跨字段预算并在 CI 校验。运行 [CUE 连接预算实验](../../labs/cue-database-budget/README.md)，核对扩容前后 Kubernetes 副本与 HikariCP 池值，以及预算上界的诊断结果。[校验 YAML](https://cuelang.org/docs/howto/validate-yaml-using-cue/)

## uv

Python 库存 Worker 可用同一份 `uv.lock` 固定开发和部署环境的依赖版本。CI 校验锁文件后同步开发依赖，部署可用 `--no-dev` 同步运行依赖。运行 [uv 库存 Worker](../../labs/uv-warehouse-dependency-groups/README.md)，核对测试环境、运行环境与过期锁文件。 [uv 锁定和同步](https://docs.astral.sh/uv/concepts/projects/sync/)

## Python packaging 版本范围

[仓库规则包补丁选择](../../labs/packaging-warehouse-patch-selection/README.md)实测数字版本顺序、兼容发布范围、候选版和无合规版本时不升级。

## pip 摘要校验

离线分发 Python 规则包时，pip 可强制安装通过摘要锁定的 wheel。[仓库规则包校验](../../labs/pip-wheel-hash-warehouse-rules/README.md)核对相同版本的不同构建与实际导入结果。

## JaCoCo

[优惠券行与分支覆盖](../../labs/jacoco-coupon-branch-coverage/README.md)实测一行已执行仍缺拒绝分支，用 agent 和 CLI 独立核对。

## Maven Resources Plugin

[分隔构建变量和运行时占位符](../../labs/maven-resource-delimiters/README.md)用正式插件核对产出的 properties，不把构建环境地址写死到部署资源。

## Maven Enforcer

Java 服务可在 Maven `validate` 阶段启用 `dependencyConvergence`，构建时检查同一坐标是否沿不同依赖路径使用不同版本。运行 [Maven Enforcer 依赖收敛](../../labs/maven-enforcer-dependency-convergence/README.md)，对照版本一致时通过，以及直接和传递依赖版本冲突时的完整路径。[依赖收敛规则](https://maven.apache.org/enforcer/enforcer-rules/dependencyConvergence.html)

## jq

发布门禁不只检查所有返回项，还要确认所有预期项确实返回。运行 [jq 仓库发布门禁](../../labs/jq-warehouse-rollout-gate/README.md)，对照空集合、版本和实例重复对退出码的影响。

对于小批量发货 JSON，jq 在登记前核对每票的仓区、文本编号和件数。运行 [发货 JSON 运单逐票核对](../../labs/jq-shipment-manifest-keys/README.md)，对照长编号做浮点运算后合并、总件数正确仍换错票。

## Git bisect

把重现业务回归的固定脚本放在被二分的工作树外，自动对比好坏版本。[优惠券边界二分](../../labs/git-bisect-coupon-boundary/README.md)核对精确定位与中间版本不可测时的候选结果。

合并全局与仓区开关时，用字段是否存在决定继承，不把显式关闭当作未配置。运行 [jq 仓区开关](../../labs/jq-warehouse-scan-overrides/README.md) 对照替代运算符与[仓区开关发布预检](../scenarios/warehouse-quota-reload.md#guard)。

## Git bundle

[发货契约离线增量](../../labs/git-bundle-shipment-contract/README.md)对照空仓能列增量头但不能验证、补齐基线后才核对候选与快进。

## Git archive

给合作方交付接口定义和公开样例时，用提交里的 `export-ignore` 过滤内部夹具，再检查归档文件本身。运行 [发货接口交付包](../../labs/git-archive-shipment-contract/README.md)，对比旧标签、未提交属性与已审核的新标签。

## Git 发布祖先检查

发布门禁先验证历史齐备，再检查已上线修订是候选祖先。运行 [Git 浅克隆祖先检查](../../labs/git-shallow-release-ancestry/README.md)，看对象齐备但中间历史缺失的不同退出码。

## Python configparser

[仓区必填配额](../../labs/configparser-picker-required-layer/README.md)实测默认叠读会在文件或字段缺失时继承，分层读取和完整校验后才切换生效值。

## Kustomize

配置用环境变量读取时，核对生成 ConfigMap 的版本名确实反映在 Pod 模板里。[实测：配置名哈希变化](../../labs/kustomize-carrier-config-rollout/README.md)。

- **适用场景**。预发与生产的大部分 Kubernetes 清单相同，只需分别管理副本数、镜像标签或命名空间。把共享资源放在 base，把环境差异放在 overlay。
- **最小接入**。先在 base 的 `kustomization.yaml` 中用 `resources` 列出 Deployment 等资源，再给各环境创建 overlay 并引用 base。用 `kustomize build overlays/production` 预览生产的完整 YAML。 [Kubernetes base 与 overlay](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/#bases-and-overlays)
- **搭配 kubeconform**。把渲染结果交给 [kubeconform](#kubeconform) 检查字段类型。运行 [预发与生产清单实验](../../labs/kustomize-overlays/README.md)，核对两个 overlay 的命名空间、副本数与镜像标签，并复现副本字段类型错误。

### 给正确的容器应用补丁

声明按容器名合并，若必须按下标先测试目标名，改完还要核对未修改的 sidecar。[实测：重排容器后的 CPU 补丁](../../labs/kustomize-container-target-guard/README.md)。

## kubeconform

- **适用场景**。在发布流水线校验已经渲染的 Kubernetes 清单，使字段类型、未知字段等结构问题在提交到集群前暴露。
- **最小接入**。先由 [Kustomize](#kustomize) 渲染，再用 `kubeconform -strict -summary -kubernetes-version 1.35.0 rendered.yaml` 对齐目标集群的 Kubernetes 版本。默认从上游下载 Schema，CI 也可提供已准备的本地 Schema。已有 CRD 的应用需给相应资源提供 Schema。 [kubeconform 选项与 Schema 位置](https://github.com/yannh/kubeconform/blob/v0.8.0/Readme.md#overriding-schemas-location)
- **验证**。运行 [环境清单实验](../../labs/kustomize-overlays/README.md#验证方法)，确认合法 Deployment 校验通过，错误用例指出 `/spec/replicas` 的类型问题。

## goleak

Go 后台盘点任务结束时可以取消 Context 并等待 Worker 退出，再让 goleak 检查新 goroutine 的残留。运行 [goleak 库存 Worker](../../labs/goleak-stock-worker-shutdown/README.md)，确认库能定位等待输入的 Worker，并在取消且等待结束后通过检查。 [goleak](https://github.com/uber-go/goleak)

## Hypothesis

仓库库存服务需要验证预占、取消和发货的不同执行顺序时，可以让 Hypothesis 生成操作序列，再用 unittest 执行，并在每步核对库存是否与订单状态一致。运行 [Hypothesis 库存状态机](../../labs/hypothesis-stock-state-machine/README.md)，观察正常库存测试和取消多退时缩短得到的失败序列。 [Hypothesis 状态机](https://hypothesis.readthedocs.io/en/latest/stateful.html)

## Conftest

渲染后的 Kubernetes Service 与 Deployment 可以交给 Conftest `--combine` 校验跨资源关系。用 Rego 检查同命名空间的工作负载模板满足 selector 的所有标签。运行 [Conftest Service 选择器](../../labs/conftest-service-deployment-selector/README.md)，核对正确、缺标签及命名空间不同的情况。[Conftest 文档](https://www.conftest.dev/)

## Syft

发布流程可将 Syft 输出与版本或制品一起保存。固定比较范围后，用软件物料清单核对直接依赖、传递依赖和版本变化。运行 [Syft + npm 锁文件实验](../../labs/syft-service-sbom/README.md)，对照仅运行依赖与包含开发依赖的结果，以及两份锁文件之间真实发生的版本变化。[Syft JavaScript 扫描](https://oss.anchore.com/docs/capabilities/javascript/)

## Cosign

发布流程可计算文件的 SHA-256 并签名摘要清单。部署端使用预先配置的发布公钥先验签清单，再对实际制品重算摘要。运行 [Cosign 发布清单](../../labs/cosign-release-manifest/README.md)，复测原始文件、文件被改以及清单也被改的结果。[Cosign 文件签名](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/)

## Harbor

Harbor 按项目管理镜像和权限。先在 Harbor 界面创建私有测试项目 `lab`，将 `registry.example.invalid` 换成自己的测试地址，使用允许推送该项目的账号。以下示例假定已有本地镜像 `demo:local`。[Docker 客户端推拉镜像](https://goharbor.io/docs/2.14.0/working-with-projects/working-with-images/pulling-pushing-images/)

```bash
REGISTRY=registry.example.invalid
IMAGE="$REGISTRY/lab/demo"
docker login "$REGISTRY"
docker tag demo:local "$IMAGE:demo-1"
docker push "$IMAGE:demo-1"
docker pull "$IMAGE:demo-1"
```

- **标识与授权**。在 Artifacts 页面或推送输出记录 digest，需要固定镜像内容时按 `仓库地址/项目/镜像名@sha256:实际摘要` 拉取。给 CI 创建有期限的项目 Robot Account，按用途授予权限。推送权限须配套拉取权限，仅部署时可授予拉取权限。把 Robot Secret 注入 CI 密钥变量，登录时通过 `--password-stdin` 传入。[标签不可变规则](https://goharbor.io/docs/2.14.0/working-with-projects/working-with-images/create-tag-immutability-rules/) · [项目 Robot Account](https://goharbor.io/docs/2.14.0/working-with-projects/project-configuration/create-robot-accounts/)
- **扫描前提**。Harbor 需要一个可用且已配置的扫描器，例如安装时启用的 Trivy，或之后接入的扫描器。为项目确认扫描器和漏洞库状态，再手动扫描制品或启用推送后自动扫描，在 Artifacts 查看报告状态。[扫描器配置](https://goharbor.io/docs/2.14.0/administration/vulnerability-scanning/)
- **故障演练**。在私有测试项目对 `demo-*` 启用标签不可变规则，尝试将内容不同的测试镜像推到已存在的 `demo-1`。确认推送被拒绝、原标签的 digest 未变。另用仅拉取的 Robot Account 验证拉取成功且推送被拒绝。[标签不可变规则](https://goharbor.io/docs/2.14.0/working-with-projects/working-with-images/create-tag-immutability-rules/)

## Argo CD

Argo CD 从 Git 的指定版本渲染并同步 Kubernetes 清单，通过 `Synced` 查看期望与实际配置是否一致，通过 `Healthy` 查看资源健康状态。下面保存为 `application.yaml`，假定 Argo CD 已安装在 `argocd`，本集群的 `delivery-lab` 测试命名空间已存在且允许同步。运行 `argocd app` 命令前先用 CLI 登录测试 Argo CD。[Application 字段](https://argo-cd.readthedocs.io/en/stable/user-guide/application-specification/) · [快速开始](https://argo-cd.readthedocs.io/en/stable/getting_started/)

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: delivery-demo
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/argoproj/argocd-example-apps.git
    targetRevision: HEAD
    path: guestbook
  destination:
    server: https://kubernetes.default.svc
    namespace: delivery-lab
```

```bash
kubectl apply -f application.yaml
argocd app diff delivery-demo
argocd app sync delivery-demo
argocd app wait delivery-demo --sync --health --timeout 120
```

- **同步选项**。先用手动同步验证。需要自动同步时，启用 `spec.syncPolicy.automated`。`prune: true` 允许自动删除已从期望清单移除的受管资源，`selfHeal: true` 用于纠正集群内的配置漂移。启用自动同步时，通常通过 Git 回退变更再同步，使用 Argo CD 的历史回滚前需关闭自动同步。[自动同步选项](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/) · [差异命令](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app_diff/) · [等待同步与健康](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app_wait/)
- **故障演练**。在测试 Application 中把 `source.path` 改为不存在的目录，检查应用条件中的清单生成错误。恢复正确路径并再次同步后，核对 `Synced` 和 `Healthy`。还可以在测试环境手动改副本数，比较启用 `selfHeal` 前后的差异和同步行为。[资源健康](https://argo-cd.readthedocs.io/en/stable/operator-manual/health/) · [自动同步选项](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/)
- **关联组件**。Argo CD 负责清单同步，Argo Rollouts 负责金丝雀、流量权重和分析步骤。[Argo Rollouts 用法](release-tools.md#argo-rollouts)

## JDK ServiceLoader

打包后验证服务描述还能发现所有必需适配器。[承运商插件：分包、覆盖和合并对照](../../labs/jdk-serviceloader-carrier-packaging/README.md)。
