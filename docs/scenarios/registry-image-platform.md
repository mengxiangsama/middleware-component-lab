# 目标仓库里的镜像能给 amd64 节点拉吗？

**解决什么业务问题？** 本地拉到了镜像，但要部署的目标仓库可能没有 amd64，或 tag 被覆盖到其他构建。检查本地平台、远端 tag 和远端镜像内容是三件事。

**建议怎么使用？** 先查目标节点及调度约束，再查部署目标 registry 的 tag。扁平索引中定位目标平台的子 manifest，再核对引用的 config。单 manifest 直接看 config。如果外层还有未解析的分支，先暂停自动发布，按摘要核对后再决定是否补推。

| 选项 | 适合哪些情况 | 证据 |
| --- | --- | --- |
| 多架构索引，固定索引摘要 | 混合节点、需要同一发行版本；多个平台都须验证 | [Distribution 隔离验收](../../labs/oci-registry-platform-gate/README.md) |
| 单平台 manifest，固定子摘要 | 明确只在一种架构调度；保留该调度条件 | [同一实验](../../labs/oci-registry-platform-gate/README.md)验真实 config |
| OSS TAR 离线交接 | 不能直接连镜像仓库时交接文件；接收后另验再入库 | 设计选择；不是 Kubernetes registry，也不是 OpenSearch 数据快照，未联调 |

接在 CI 发布后、部署前。远端 tag 已经被重指时不要用临时本地缓存「证明」部署安全；如果只验证了 metadata，不要推断镜像一定可执行。运行 `sh labs/oci-registry-platform-gate/verify.sh`，[对照验证](../../labs/oci-registry-platform-gate/verify.py)与[校验代码](../../labs/oci-registry-platform-gate/platform_gate.py)。实际联调真实回环 Registry 与 HTTP 读取，未接 ACR、OSS、Docker 或 ACK。

<a id="unresolved-platform"></a>
## 外层没有 amd64 标签，内层却有镜像，是否必须重建？

先保留目标仓库、tag 对应的根摘要和节点约束。只有直接描述都能核对的扁平索引，才可据其声明判断缺少目标平台。嵌套索引或缺少 `platform` 时，外层信息不够。若直接匹配与未解析分支并存，也不能断言唯一匹配。

遇到 `platform unresolved` 时停止自动部署。用支持嵌套的客户端按根摘要逐层核对。已核实叶子且节点限定为单平台时可以固定子摘要。要兼容多种节点，逐平台核实或重新发布明确标注各平台的扁平索引。只有确认目标平台制品确实缺失后，才考虑补推或重建。传输失败时先恢复连接，同一摘要重试，避免再次查询 tag 时指向了别的构建。

2026-12-14 在 macOS arm64、Go 1.24.2、Python 3.13.7 和 Distribution 3.0.0 上运行上方命令。12 组未决索引均暂停，按内层和叶子摘要分别查到了相同的 amd64 manifest 与 config。见[依赖、命令行退出状态及验证证据](../../labs/oci-registry-platform-gate/README.md#unresolved-platform)。本例不自动遍历整棵索引，也未验证运行时能从根索引选中并启动该镜像。

<a id="entrypoint-linux-exec"></a>

## 镜像平台已经是 amd64，为什么入口或 helper 还是起不来？

先核对部署用的 manifest 摘要，再按层区分：目标仓库能否拉取 → 直接入口是否能执行 → 入口调用的 helper 是否匹配目标架构。看到入口日志时先查后续程序；没看到入口日志时先查入口权限、首行、解释器，不能只用 shell 手动运行来判定。

[回环 Registry 与 Linux 启动对照](../../labs/oci-registry-platform-gate/README.md#entrypoint-linux-exec) · [可运行验证](../../labs/oci-registry-platform-gate/verify_runtime.py)。在相同 amd64 config 下，真实 Registry 均能查到；Linux 主机直接执行能区分 CRLF 入口的 ENOENT、缺权限的 EACCES 和 arm64 helper 的 ENOEXEC。用 `sh labs/oci-registry-platform-gate/verify-runtime.sh` 复现。不是容器、Canal 或 ACK 启动证明。
