# 目标仓库里的镜像能给 amd64 节点拉吗？

**解决什么业务问题？** 本地拉到了镜像，但要部署的目标仓库可能没有 amd64，或 tag 被覆盖到其他构建。检查本地平台、远端 tag 和远端镜像内容是三件事。

**建议怎么使用？** 先查目标节点及调度约束，再查部署目标 registry 的 tag。扁平索引先定位目标平台的子 manifest，单 manifest 可直接读取。索引里出现 BuildKit 随附证明时，先看[未知平台与镜像配对](#buildkit-pairs)。两种情况都先核对[发布标签与制品用途](#artifact-review)，再查镜像配置。如果外层还有未解析的分支，先暂停自动发布，按[固定根摘要逐层核对](#tree-audit)后再决定是否补推。若清单仍在但层拉取失败，检查[所选平台的镜像层](#selected-layers)。

| 选项 | 适合哪些情况 | 证据 |
| --- | --- | --- |
| 多架构索引，固定索引摘要 | 混合节点、需要同一发行版本；多个平台都须验证 | [Distribution 隔离验收](../../labs/oci-registry-platform-gate/README.md) |
| 单平台 manifest，固定子摘要 | 明确只在一种架构调度；保留该调度条件 | [同一实验](../../labs/oci-registry-platform-gate/README.md)验真实 config |
| OSS TAR 离线交接 | 不能直接连镜像仓库时交接文件；接收后另验再入库 | 设计选择；不是 Kubernetes registry，也不是 OpenSearch 数据快照，未联调 |

接在 CI 发布后、部署前。远端 tag 已经被重指时不要用临时本地缓存「证明」部署安全；如果只验证了 metadata，不要推断镜像一定可执行。运行 `sh labs/oci-registry-platform-gate/verify.sh`，[对照验证](../../labs/oci-registry-platform-gate/verify.py)与[校验代码](../../labs/oci-registry-platform-gate/platform_gate.py)。实际联调真实回环 Registry 与 HTTP 读取，未接 ACR、OSS、Docker 或 ACK。

<a id="unresolved-platform"></a>
## 外层没有 amd64 标签，内层却有镜像，是否必须重建？

先保留目标仓库、tag 对应的根摘要和节点约束。只有直接描述都能核对的扁平索引，才可据其声明判断缺少目标平台。嵌套索引或缺少 `platform` 时，外层信息不够。若直接匹配与未解析分支并存，也不能断言唯一匹配。

遇到 `platform unresolved` 时停止自动部署。用支持嵌套的客户端按根摘要逐层核对。回环实验可使用下方的 `--tree` 模式。已核实叶子且节点限定为单平台时可以固定子摘要。要兼容多种节点，逐平台核实或重新发布明确标注各平台的扁平索引。只有确认目标平台制品确实缺失后，才考虑补推或重建。传输失败时先恢复连接，同一摘要重试，避免再次查询 tag 时指向了别的构建。

2026-12-14 在 macOS arm64、Go 1.24.2、Python 3.13.7 和 Distribution 3.0.0 上运行上方命令。12 组未决索引均暂停，按内层和叶子摘要分别查到了相同的 amd64 manifest 与 config。见[依赖、命令行退出状态及验证证据](../../labs/oci-registry-platform-gate/README.md#unresolved-platform)。这次验证使用默认直接检查，未自动遍历整棵索引，也未验证运行时能从根索引选中并启动该镜像。

<a id="tree-audit"></a>
## 同一个镜像有两条 amd64 路径，能自动选一条吗？

**先确认候选和路径，再决定要不要重新发布。** 对能读取的目标仓库，固定本次发布的根摘要，用 [`--tree` 诊断](../../labs/oci-registry-platform-gate/README.md#tree-audit)核对所有受支持的分支。它多读每个叶子的 config，适合追查缺标签、重复引用或清理导致的悬空引用。只有一个平台且已经拿到可信的叶子摘要时，可直接核对该叶子，代价是无法判断整棵树还有没有其他候选。

| 诊断结果 | 发布方下一步 |
| --- | --- |
| 仅一条匹配路径 | 核对返回的根、逐层摘要与 config。对限定节点可进一步验签、拉取和试启动该叶子。混合节点逐平台验证并另查运行时如何选择 |
| 两条路径，同一叶子 | 先查发布工具是否重复引用。无需据此构建第二份镜像，整理索引后复核 |
| 两条路径，不同叶子 | 核对各自的来源、变体和节点要求，不能用相同的 config 摘要代替 manifest 身份 |
| 全部核完且缺目标 | 确认仓库和版本后补发对应平台。若仍有 404、平台冲突或超限，暂停发布，先处理未决分支 |

接在发布流水线的只读检查阶段。清理与核对并发时，保留错误中的根和子摘要。若有可信的原件，恢复缺失内容后按**原根摘要**重试。若源内容改变，发布新索引并按新摘要重新验收，不能把新 tag 的结果记到旧版本。

2026-12-15 在 macOS arm64、Go 1.24.2、Python 3.13.7、Distribution 3.0.0 上运行 `sh labs/oci-registry-platform-gate/verify.sh`。真实回环仓库验证嵌套唯一命中、两种多路径、tag 改指、子索引删除与恢复。见[检查器](../../labs/oci-registry-platform-gate/platform_gate.py)、[数据与断言](../../labs/oci-registry-platform-gate/verify.py)和[核对输出](../../labs/oci-registry-platform-gate/README.md#tree-audit)。只验证元数据，未验证 containerd 选取、ACR 权限或 ACK 启动。

<a id="artifact-review"></a>
## 发布报告和镜像都写着 amd64，部署流水线该拿哪个摘要？

**解决什么问题？** 仓库里的批次报告复用了镜像 config，标签也可能指错。平台相符无法证明这个 manifest 应交给部署步骤。

**建议怎么用？** 发布时分开记录镜像和报告的用途与摘要。部署前按可信记录去目标仓库核对镜像 manifest。单平台可直接验已知镜像摘要。要检查整份交付，选[逐层核对](#tree-audit)，多读其他平台的分支。

[检查器](../../labs/oci-registry-platform-gate/platform_gate.py)遇到已读正文的 `artifactType` 或 `subject`，以及子描述符的 `artifactType` 时暂停复核。关联声明本身不足以判定内容类型。收到 `platform unresolved` 时停止传递摘要，核对发布记录，别把它当成缺平台。改回正确标签后重新核验，后续按核实过的摘要交接。

macOS arm64 准备 Python 3、Go 1.23.7 或以上、curl、tar、shasum 和下载网络。从仓库根运行[脚本](../../labs/oci-registry-platform-gate/verify.sh)。

```sh
sh labs/oci-registry-platform-gate/verify.sh
```

**2026-12-16 实测**　Distribution 3.0.0 回环仓库中，13 个需复核的引用分别用默认和全树模式检查，均退出 1 且标准输出为空。标签改回普通镜像后恢复，旧报告摘要仍被拦截。另验只在 ARM 分支正文标注报告时，默认模式能选中 amd64，但只有全树模式发现该报告。[数据和断言](../../labs/oci-registry-platform-gate/verify.py) · [前后对照、命令与证据](../../labs/oci-registry-platform-gate/README.md#artifact-review)。未测试无标记制品识别、签名验证或实际容器启动。

<a id="buildkit-pairs"></a>
## BuildKit 多了 unknown/unknown，能跳过它直接部署 amd64 吗？

**先查这份交付是否约定每个平台都有随附证明。** 未知平台可能是证明清单，也可能是残缺的镜像描述。既不能凭它判定缺少 amd64，也不能直接忽略。即使报告复用了 amd64 配置，也不要把报告的摘要当成部署目标。

- 普通镜像沿用[用途复核](#artifact-review)。[检查器](../../labs/oci-registry-platform-gate/platform_gate.py)默认和全树模式遇到 Docker 引用标记或读到 in-toto 层时都会暂停。嵌套索引查[整棵树](#tree-audit)。
- 发布方约定扁平 OCI 索引、每个平台一份 BuildKit 格式的证明清单时，复制完镜像后用 `--buildkit-pairs`。按原根摘要把每个镜像与报告一一对应，逐条核对声明中的所有 subject 是否指向该镜像。成功后看 `manifest_digest` 选镜像，用 `pairs` 查关联报告。需回读所选镜像的小层时再加 `--check-layers`。
- 这是整批核对。实测 ARM 声明缺失会阻断 amd64 交接。并发清理后保留根和报告摘要，补回原字节后按原根重试。标签指向另一批次无法修复旧引用。若只核对一份已批准的镜像摘要，不能据此宣称整批证明齐全。

按[环境、命令和输出](../../labs/oci-registry-platform-gate/README.md#buildkit-pairs)，从根目录运行 `sh labs/oci-registry-platform-gate/verify.sh`。2026-12-20 在 macOS arm64、Go 1.24.2、Python 3.13.7、Distribution 3.0.0 上[真实回环验证](../../labs/oci-registry-platform-gate/verify.py)。两份镜像、两份报告、三条声明正确对应，20 组异常均退出 1 且未输出部署摘要。使用合成数据，未运行 BuildKit 构建、验证证明真伪或启动容器。

<a id="selected-layers"></a>
## 平台和 config 都查得到，为什么拉取镜像层还会报 404？

**解决什么业务问题？** 根索引和 manifest 仍可读，部署节点按固定摘要取第二层时失败。即便同名标签已更新成功，原版本也可能仍缺文件。

**建议怎么使用？** 复制镜像后、部署前，按目标仓库的原根摘要运行 `--check-layers`。Distribution 提供 blob，[检查器](../../labs/oci-registry-platform-gate/platform_gate.py)按顺序核对存储字节数、摘要和未压缩层的 DiffID。排查平台声明时先只查元数据，节省下载。遇到嵌套索引时加 [`--tree`](#tree-audit) 核对所有分支的元数据，层内容仍只验证选中的平台。拉取成功后才报错，另查[入口与 helper](#entrypoint-linux-exec)。

- Mac arm64 准备 Python 3.13、Go 1.23.7 或以上、curl、tar、shasum。仓库根运行 `sh labs/oci-registry-platform-gate/verify.sh`。见[命令、结果与恢复步骤](../../labs/oci-registry-platform-gate/README.md#selected-layers)及[验收断言](../../labs/oci-registry-platform-gate/verify.py)。
- 2026-12-17，真实 Distribution 3.0.0 回环仓库移除第二层后，元数据仍匹配，查层退出 1 且没有部署输出。改用相同内容重新压缩的层后，新标签可用，旧根仍报 404。补回原字节并重查原根，结果与原先相同。
- 只读重试固定原摘要，保留发布期间所需的层，防止检查后又被清理。混合节点分别验证每个平台。只验合成小层，最多 16 层，单层存储与解压后各限 4 MiB。未验证生产拉取、容器启动或 ACR/ACK。

<a id="entrypoint-linux-exec"></a>

## 镜像平台已经是 amd64，为什么入口或 helper 还是起不来？

先核对部署用的 manifest 摘要，再按层区分：目标仓库能否拉取 → 直接入口是否能执行 → 入口调用的 helper 是否匹配目标架构。看到入口日志时先查后续程序；没看到入口日志时先查入口权限、首行、解释器，不能只用 shell 手动运行来判定。

[回环 Registry 与 Linux 启动对照](../../labs/oci-registry-platform-gate/README.md#entrypoint-linux-exec) · [可运行验证](../../labs/oci-registry-platform-gate/verify_runtime.py)。在相同 amd64 config 下，真实 Registry 均能查到；Linux 主机直接执行能区分 CRLF 入口的 ENOENT、缺权限的 EACCES 和 arm64 helper 的 ENOEXEC。用 `sh labs/oci-registry-platform-gate/verify-runtime.sh` 复现。不是容器、Canal 或 ACK 启动证明。

<a id="selected-zstd-layers"></a>

## 镜像改用 zstd 压缩后，能不能用旧 DiffID 当作仓库里的层摘要？

**不能。** 按部署选中的根摘要回读，先对照压缩字节的长度和 blob SHA-256，再验证解压后的 DiffID。即便 config 一样，换压缩后的 manifest 也可能不同。只查平台用元数据门禁；验证可读层则需目标仓库逐层检查。

[运行与边界](../../labs/oci-registry-platform-gate/README.md#selected-zstd-layers) · [检查器](../../labs/oci-registry-platform-gate/platform_gate.py) · [真实回环断言](../../labs/oci-registry-platform-gate/verify.py)。Distribution 3.0.0＋zstd 1.5.7 验证小层成功、截断和错 DiffID 均拦。未拉起容器，未接 ACR/ACK 或 OSS。
