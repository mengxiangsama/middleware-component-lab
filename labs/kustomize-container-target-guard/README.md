# Kustomize：给发货主容器调 CPU，不要改错新加的 sidecar

**解决什么问题？** 发货 Deployment 用 JSON Patch 给列表里的第一个容器加 CPU。底层模板把指标 sidecar 放到主容器前面后，位置补丁仍能成功渲染，但 CPU 加给了错误对象。两个容器本来都有这个字段，类型校验也未必能发现对象选错。

**怎么使用？** 对内置 Deployment 的 `containers` 优先按 `name` 做战略合并补丁。必须用 JSON Patch 下标时，先 `test` 容器名，再 `replace`。渲染失败就阻断发布；渲染成功也核对主容器与 sidecar 的值。

以 `patches[].patch` 的内联战略合并为例，先匹配 Deployment，再由容器名定位：

```yaml
patches:
  - target:
      kind: Deployment
      name: shipment-dispatch
    patch: |-
      apiVersion: apps/v1
      kind: Deployment
      metadata:
        name: shipment-dispatch
      spec:
        template:
          spec:
            containers:
              - name: dispatch
                resources:
                  limits:
                    cpu: 500m
```

若用位置式补丁，确认位置的操作在前：

```yaml
- op: test
  path: /spec/template/spec/containers/0/name
  value: dispatch
- op: replace
  path: /spec/template/spec/containers/0/resources/limits/cpu
  value: 500m
```

## 最小实测

Kustomize 5.8.1、Python 3.12 和 PyYAML 6.0.3。在仓库根运行（先按官方发行页安装对应平台的二进制）：

```sh
t=$(mktemp -d)
trap 'rm -rf -- "$t"' EXIT
python3 -m pip install --no-cache-dir --target "$t" 'PyYAML==6.0.3'
PYTHONPATH="$t" python3 -B labs/kustomize-container-target-guard/verify.py "$(command -v kustomize)"
```

基线主容器 CPU 200m、指标 100m。调换顺序后，直接按位置发布会留下主容器 200m、错调指标到 500m；加断言的版本在顺序变化时非零退出且没有发布输出。按名合并不受这两种顺序影响，主容器 500m、指标 100m，镜像与内存限制保持原样。按名合并可能在找不到该名时追加容器，所以仍要核对容器集合；不要把内置 Deployment 的合并规则套到所有 CRD 列表。

只运行官方 Kustomize 在临时目录渲染，未访问集群或拉取镜像。[Kubernetes patches](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/#customizing) · [JSON Patch 的 test](https://www.rfc-editor.org/rfc/rfc6902#section-4.6) · [Kustomize 5.8.1](https://github.com/kubernetes-sigs/kustomize/releases/tag/kustomize/v5.8.1)
