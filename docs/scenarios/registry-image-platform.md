# 目标仓库里的镜像能给 amd64 节点拉吗？

**解决什么业务问题？** 本地拉到了镜像，但要部署的目标仓库可能没有 amd64，或 tag 被覆盖到其他构建。检查本地平台、远端 tag 和远端镜像内容是三件事。

**建议怎么用？** 先查目标节点及调度约束，检查部署目标 registry 的 tag；索引中定位目标平台的子 manifest，再核对被引用的 config 平台。只有单 manifest 时直接看 config。将经过核验的 digest 用于部署；断网、未授权、404、明确缺目标平台分别处理。

| 选项 | 适合哪些情况 | 证据 |
| --- | --- | --- |
| 多架构索引，固定索引摘要 | 混合节点、需要同一发行版本；多个平台都须验证 | [Distribution 隔离验收](../../labs/oci-registry-platform-gate/README.md) |
| 单平台 manifest，固定子摘要 | 明确只在一种架构调度；保留该调度条件 | [同一实验](../../labs/oci-registry-platform-gate/README.md)验真实 config |
| OSS TAR 离线交接 | 不能直接连镜像仓库时交接文件；接收后另验再入库 | 设计选择；不是 Kubernetes registry，也不是 OpenSearch 数据快照，未联调 |

接在 CI 发布后、部署前。远端 tag 已经被重指时不要用临时本地缓存「证明」部署安全；如果只验证了 metadata，不要推断镜像一定可执行。运行 `sh labs/oci-registry-platform-gate/verify.sh`，[对照验证](../../labs/oci-registry-platform-gate/verify.py)与[校验代码](../../labs/oci-registry-platform-gate/platform_gate.py)。实际联调真实回环 Registry 与 HTTP 读取，未接 ACR、OSS、Docker 或 ACK。
