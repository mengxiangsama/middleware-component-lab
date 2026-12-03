# Conftest + Kubernetes：发布前检查 Service 选择器

仓库库存 API 改了 Pod 标签，旧 Service 选择器还指向原值时，Service 可能失去后端。将 Kustomize 或 Helm 渲染后的 Deployment 和 Service 一起交给 Conftest，可以在发布前用 Rego 检查两个清单之间的关系。

## 接入发布流程

1. 将 [service_backends.rego](policy/service_backends.rego) 放入流水线的策略目录。发布目标的命名空间应写入渲染后的 `metadata.namespace`，示例将省略的值按 `default` 处理。
2. 使用 `conftest test --combine --policy policy rendered.yaml` 检查完整的渲染产物，或者将各个 YAML 文件一同传入。Conftest 用 `--combine` 把这些文档放入同一次 Rego 求值。
3. 规则适用于同一发布产物中由 Deployment 提供后端的 Service。它检查同一命名空间中是否存在一个 `spec.template.metadata.labels` 包含全部选择器键和值的 Deployment。无选择器的 Service 可以另行配置 EndpointSlice，示例允许它通过这条检查。
4. 用 Conftest 退出码控制是否继续发布。失败信息会显示 Service 的命名空间和名称。

## 本地验证

实测使用发布版 Conftest 0.71.1（内置 OPA 1.21.1）与 Python 3.13.7。按官方 release 的 `checksums.txt` 核对适用平台的下载包并解压，再把下方路径替换为本地二进制路径。验证脚本只读取本地清单。

```bash
cd labs/conftest-service-deployment-selector
python3 -B verify.py --conftest /path/to/conftest
```

| 输入 | 实测结果 |
| --- | --- |
| 同命名空间的 Deployment 同时匹配 `app` 和 `role` | 退出码 0 |
| `app` 相同，Service 的 `role` 为 `worker`，Pod 模板的 `role` 为 `api` | 退出码 1，报告 `warehouse-preview/warehouse-stock` |
| 两个标签均匹配，Service 改到 `warehouse-prod` | 退出码 1，报告 `warehouse-prod/warehouse-stock` |

三次验证都带上独立的无选择器 Service `warehouse-carrier`，它未产生策略失败。

## 官方参考

- [Conftest 0.71.1 发布包与校验文件](https://github.com/open-policy-agent/conftest/releases/tag/v0.71.1)
- [Conftest 合并多个输入](https://www.conftest.dev/options/#combine)
- [Kubernetes Service 与 Pod 选择器](https://kubernetes.io/docs/concepts/services-networking/service/#defining-a-service)
