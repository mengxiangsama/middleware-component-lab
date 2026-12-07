# Kustomize：改发货规则后，Deployment 必须引用对应的配置版本

**解决什么问题：** 发货进程从 ConfigMap 读取路由版本环境变量。只改固定名字的 ConfigMap，不会改变 Deployment 的 Pod 模板，现有进程的环境变量也不会因此更新。看清单时容易以为整个服务已经使用新规则。

**怎么使用：** 用 `configMapGenerator` 从规则文件生成配置，保留默认内容哈希后缀；Deployment 在 `envFrom.configMapRef.name` 写原始逻辑名。调用 `kustomize build`，检查生成的 ConfigMap 和 Pod 引用同名；修改规则后再渲染，名字和 Pod 模板引用都应该变化。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/kustomize-carrier-config-rollout/requirements.txt
.venv/bin/python -B labs/kustomize-carrier-config-rollout/verify.py "$(command -v kustomize)"
```

需要官方 Kustomize 5.8.1 与 Python 3。实测两版 `ROUTE_REV=v1/v2`，开启哈希时两个名字都匹配各自 ConfigMap，Pod 模板变化，镜像不变。对照关闭后缀，ConfigMap 数据变了，但两个名字都叫 `carrier-rules`，Pod 模板完全一样。这里只用四次真实渲染验证 YAML，没有访问集群、拉镜像或实测 Deployment 滚动。

正式发布还要通过准入和就绪检查、核对新 Pod 实际读到新版本。不要只按新清单立刻删旧 ConfigMap，先确认是否还有旧 Pod 引用、以及回滚是否需要。这个例子针对环境变量读取；挂载文件和应用主动重载是另一套机制。

[Kubernetes Kustomize generators](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/#configmapgenerator) · [ConfigMap 环境变量的更新](https://kubernetes.io/docs/tutorials/configuration/updating-configuration-via-a-configmap/) · [Kustomize 5.8.1 官方发布](https://github.com/kubernetes-sigs/kustomize/releases/tag/kustomize%2Fv5.8.1)
