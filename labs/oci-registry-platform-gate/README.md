# 目标镜像仓库核对：有 tag 不等于有 amd64

**解决什么问题？** Mac 下载、打包或转存了镜像，ACK 节点需要 linux/amd64，但目标仓库同名 tag 只有 arm64。只看本地 Docker 或 tag 名会放过；网络 EOF 又不能证明少架构。

**建议怎么用？** 先查部署节点架构，再查**将要部署的目标仓库**。镜像索引要找目标平台的描述，再取对应子 manifest 和 config 核对；单架构 tag 直接验 config。记录索引摘要和目标子摘要，不用 tag 名冒充不可变引用。还应检查节点所需 CPU 变体、入口和真实运行能力。

1. 从已有授权的发布环境查节点标签，例如 `kubectl get nodes -L kubernetes.io/arch`，确认实际会调度到哪个架构。若节点混合，明确全架构需求，或相应约束调度。用 `docker buildx imagetools inspect TARGET/REPO:TAG` 查远端，不用本地 `docker image inspect` 代替；对单 manifest 还要使用当前 OCI 客户端读取该 digest 的 config。这样才能分开网络失败、找不到 tag、没有目标平台及 metadata 不一致。
2. 通过后以受验证的索引摘要部署多架构，或在既定平台的调度约束下 pin 子 manifest 摘要。摘要必须来自 **目标** repo；只剩 tag 而发行仓库清理了旧摘要时仍不能拉取。真正发布前仍需签名、权限、层完整性以及实际拉取/启动验证。
3. ACK 应从 ACR 等容器仓库拉；把镜像 TAR 放 OSS 只适用于离线交接，下载后加载、验架构、按需推 registry。OpenSearch 索引快照是业务数据备份，不是镜像文件。

```sh
sh labs/oci-registry-platform-gate/verify.sh
```

Linux x86_64、Python 3、curl、tar、sha256sum。脚本下载并核对上游 **OCI Distribution 3.0.0** 二进制，创建临时回环仓库，上传一个不能启动的合成层和多种 manifest。也可传入同版发行归档；仍校验固定摘要。验证代码 [verify.py](verify.py)，[只读校验命令](platform_gate.py)限定回环、匿名、不跟随跳转，适用于此实验，**不直接当作云 ACR 客户端**。

| 测试 | 2026-12-12 实测 |
| --- | --- |
| 同 tag 的 OCI 索引含 arm64、amd64 | 真实 HTTP 取各自子 manifest 和 config，摘要验证通过；amd64 子摘要不等于索引摘要 |
| 同 tag 改指 ARM-only | amd64 gate 拒绝，原索引和原 AMD64 子摘要在仍保留时可以读回 |
| ARM 单 manifest 或索引宣称 AMD64、实际 config ARM | gate 均拒绝；不把标签信作最终证据 |
| 两个候选、404 或已停止的 registry | 歧义、找不到和传输失败各自报告，不猜架构 |

托管 Debian 13 x86_64、CPython 3.12.16、真实 Distribution 3.0.0。只验证 OCI metadata/摘要和人工合成平台；没有执行镜像、验证 CPU variant 兼容性、嵌套索引、Docker mediaType 实例、签名、ACR/OSS 凭据或 ACK。官方：[OCI 索引](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)、[镜像配置](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md)、[Distribution 发行](https://github.com/distribution/distribution/releases/tag/v3.0.0)、[imagetools inspect](https://docs.docker.com/reference/cli/docker/buildx/imagetools/inspect/)、[节点标签](https://kubernetes.io/docs/reference/node/node-labels/)。
