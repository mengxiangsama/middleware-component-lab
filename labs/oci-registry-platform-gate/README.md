# 目标镜像仓库核对：有 tag 不等于有 amd64

**解决什么业务问题？** ACK 节点需要 linux/amd64。目标仓库的同名 tag 可能只剩 arm64，也可能把 amd64 放在内层索引里。把后者误判为缺架构会导致无谓重建。另有一个直接匹配时，忽略未核实的分支还可能错误放行。

**建议怎么使用？** 在发布后、部署前核对**目标仓库**。对于描述完整的扁平索引，只接受一个直接匹配，并校验对应 manifest 和 config。遇到随镜像发布的构建证明，先核对[镜像和声明的对应关系](#buildkit-pairs)。单 manifest 先核对[制品用途](#artifact-review)，再验 config。遇到[嵌套或描述不全](#unresolved-platform)时暂缓自动部署，按[根摘要逐层查证](#tree-audit)。交付前可[回读选中镜像的层](#selected-layers)，另行确认节点所需 CPU 变体和运行能力。

1. 从已有授权的发布环境查节点标签，例如 `kubectl get nodes -L kubernetes.io/arch`，确认实际会调度到哪个架构。若节点混合，明确全架构需求，或相应约束调度。用 `docker buildx imagetools inspect TARGET/REPO:TAG` 查远端，不用本地 `docker image inspect` 代替；对单 manifest 还要使用当前 OCI 客户端读取该 digest 的 config。这样才能分开网络失败、找不到 tag、没有目标平台及 metadata 不一致。
2. 通过后以受验证的索引摘要部署多架构，或在既定平台的调度约束下 pin 子 manifest 摘要。摘要必须来自 **目标** repo；只剩 tag 而发行仓库清理了旧摘要时仍不能拉取。真正发布前仍需签名、权限、层完整性以及实际拉取/启动验证。
3. ACK 应从 ACR 等容器仓库拉；把镜像 TAR 放 OSS 只适用于离线交接，下载后加载、验架构、按需推 registry。OpenSearch 索引快照是业务数据备份，不是镜像文件。

```sh
sh labs/oci-registry-platform-gate/verify.sh
```

<a id="registry-setup"></a>

从仓库根运行。准备 Python 3（开启断言）、tar 和 curl，按主机选择 [verify.sh](verify.sh) 对应的依赖。可把下表对应归档的路径作为唯一参数，省去下载，仍会校验固定 SHA-256。摘要不符时先核对上游发布内容，不跳过校验。

| 主机 | Registry 来源与依赖 |
| --- | --- |
| macOS arm64 | shasum、Go 1.23.7 或以上。用 Distribution v3.0.0 的[固定源码提交](https://github.com/distribution/distribution/tree/9ed95e7365224025ee89365e12cf128e1f1bf965)和随附 vendor 依赖在临时目录编译，关闭模块下载。预取使用[这一份源码归档](https://codeload.github.com/distribution/distribution/tar.gz/9ed95e7365224025ee89365e12cf128e1f1bf965) |
| Linux x86_64 | sha256sum、上游发行的 `registry_3.0.0_linux_amd64.tar.gz`，直接运行二进制 |

[verify.py](verify.py) 启动独立的 Distribution 3.0.0，只监听随机回环端口，核对本轮响应标识后上传合成层和 manifest。退出时关闭进程并清理数据。合成层无法运行。[只读校验命令](platform_gate.py)限定匿名回环访问，禁用跳转。实际 ACR 需要另接已授权客户端。

<a id="unresolved-platform"></a>
## 没有直接标注 amd64，应该重建镜像吗？

先区分下面几种结论。检查索引时，[select_direct](platform_gate.py) 查看全部直接描述符，再决定是否存在唯一候选。结果针对目标仓库当时的指定摘要，tag 更新后应重新检查。

| 结果 | 含义和下一步 |
| --- | --- |
| 返回平台、根摘要、manifest 摘要和 config 摘要 | 在本例支持的范围内匹配。单 manifest 的根与 manifest 摘要相同。按计划调度的平台逐个验证，再做实际拉取、验签和启动检查 |
| `platform absent from direct index declarations` | 扁平索引的直接声明都可判读，但没有目标平台。先核对是否用错仓库或 tag、转存是否只推了单架构，再决定是否补发 |
| `platform unresolved` | 存在嵌套索引、需复核的制品声明、无法归类的子类型或不完整的平台。即便有一个直接匹配，也不输出部署摘要。先检查未解析分支 |
| `multiple matches`、config 冲突、HTTP 404 或传输失败 | 分别查 CPU 变体和选择策略、重核元数据、检查引用是否保留或恢复连接。网络失败不能用来推断镜像平台 |

[OCI 索引规范](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)允许嵌套和省略 `platform`。这里的严格条件是实验的发布策略。直接子项要有明确的 `os` 和 `architecture`，按小写名称比较。带空格、`unknown` 或未识别的附加制品都需复核，不据此宣称索引损坏。默认模式不递归选取叶子。

看到未决时，在同一仓库从固定根摘要开始，用支持嵌套的客户端逐层核对描述符、摘要、大小和类型，核实叶子 config。若已核实单个叶子且节点限定平台，可固定该叶子。混合节点则应逐平台核验，或重新发布有明确平台声明的扁平索引。直接指定叶子可读并不证明运行时能从原 tag 选中它。

### 2026-12-14 本机验证

macOS 26.5 arm64、CPython 3.13.7、Go 1.24.2，真实 Distribution 3.0.0 回环 HTTP。修复前，外层只含未标平台的内层索引时返回缺平台，按内层摘要却能找到 amd64。直接匹配与嵌套分支混合时，旧检查器不论顺序都放行。

修复后核对 12 组未决索引，含带和不带平台的内层索引、缺失与不完整的平台字段、未知子类型和混合顺序。抽查其中 3 组命令行，均退出 1，标准输出为空。另以独立引用访问内层索引和无平台标签的叶子，均核实了同一份 amd64 manifest 和 config。运行时应看到以下两行。

```text
PASS unresolved indexes=12; CLI refused 3 with no deployment output
PASS pinned inner index and unlabelled leaf resolve to the same AMD64 manifest and config
```

同时回归下表原有路径。本次仅在 macOS 上运行，未测集群如何选择嵌套镜像、实际镜像启动或云仓库访问。

| 测试 | 2026-12-12 实测 |
| --- | --- |
| 同 tag 的 OCI 索引含 arm64、amd64 | 真实 HTTP 取各自子 manifest 和 config，摘要验证通过；amd64 子摘要不等于索引摘要 |
| 同 tag 改指 ARM-only | amd64 gate 拒绝，原索引和原 AMD64 子摘要在仍保留时可以读回 |
| ARM 单 manifest 或索引宣称 AMD64、实际 config ARM | gate 均拒绝；不把标签信作最终证据 |
| 两个候选、404 或已停止的 registry | 歧义、找不到和传输失败各自报告，不猜架构 |

2026-12-12 在托管 Debian 13 x86_64、CPython 3.12.16、真实 Distribution 3.0.0 上只验证 OCI metadata/摘要和人工合成平台；没有执行镜像、验证 CPU variant 兼容性、嵌套索引、Docker mediaType 实例、签名、ACR/OSS 凭据或 ACK。官方：[OCI 索引](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)、[镜像配置](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md)、[Distribution 发行](https://github.com/distribution/distribution/releases/tag/v3.0.0)、[imagetools inspect](https://docs.docker.com/reference/cli/docker/buildx/imagetools/inspect/)、[节点标签](https://kubernetes.io/docs/reference/node/node-labels/)。

<a id="tree-audit"></a>
## 多层索引核对与被清理的分支恢复

**解决什么业务问题？** 发布检查已看到一个 amd64，旁边还有一个没有平台声明的子索引。里面可能是同一个镜像、另一份 amd64，或者已被清理。只查第一条路径会遗漏这些区别。

**建议怎么使用？** 默认模式仍适合直接声明完整的扁平索引。需要查清全部候选时，才在受信任的回环实验仓库运行 [`platform_gate.py`](platform_gate.py) 的 `--tree`。它需要读取更多元数据。它不改变原来的发布策略，也不决定节点实际选哪份镜像。

从仓库根执行，依赖及预取方式见页首。该命令自己创建并关闭测试仓库，无需 Docker 或云账号。

```sh
sh labs/oci-registry-platform-gate/verify.sh
```

在[测试代码](verify.py)的 `exercise_tree` 中，`command` 以 `--tree URL REPO REFERENCE linux/amd64` 调用脚本。若自行准备了仍在运行的匿名回环测试仓库，可用下面的命令。把 `BASE` 设为带端口的 `http://127.0.0.1` 地址，`REPO` 为仓库名，`ROOT` 为已记录的 `sha256:…` 根摘要。

```sh
python3 -B labs/oci-registry-platform-gate/platform_gate.py --tree "$BASE" "$REPO" "$ROOT" linux/amd64
```

1. 用 tag 启动检查时只解析一次根，后续按摘要获取。逐条核对描述符的类型、长度和 SHA-256，读取每个镜像 manifest 的 config 并校验长度与摘要。省略 `platform` 时可由叶子 config 判定。沿途声明若存在，必须有完整且一致的 OS 和架构，已声明的变体彼此不能冲突。
2. 只有完整检查后恰好一条匹配路径才退出 0。核对 JSON 中的 `audit=metadata-only`、`root_digest`、`path` 首尾、`manifest_digest` 和 `config_digest`。多条匹配即便指向同一摘要也会暂停。这项保守策略用于发布排查，运行时可有不同选取规则。
3. 失败退出 1，标准输出为空。看标准错误中的 `paths` 和 `manifests` 区分重复路径与不同制品。全树核完无匹配才报 `platform absent after tree audit`。分支不完整、冲突、未知类型、超限或子项 404 均按未决处理。记录根和出错的子摘要，先恢复该引用再重查。根摘要无法读取时先排查请求和仓库。
4. 只读重试不会修改仓库。仅测试夹具为一次性实例启用删除，先用含直接命中的索引做基线，再删除其另一子索引。核实 404 后按相同摘要重新上传原始内容，确认整份诊断与删除前相等。检查器本身只发送 GET。

### 2026-12-15 本机验证

macOS 26.5 arm64、CPython 3.13.7、Go 1.24.2、Distribution 3.0.0。回环 Registry 实际收发合成 OCI 元数据和夹具层。5 次节点访问中有 2 个叶子，唯一匹配路径含根在内共 4 个摘要。把 tag 改到仅含 arm64 的树后重查缺失，原根仍得到原结果。第二个 amd64 manifest 仅修改注解，config 相同，仍算不同制品。

```text
PASS tree nodes=5 leaves=2 path=4; retag absent, pinned root unchanged
PASS matching paths=2 manifests=1 or 2; both refused without CLI output
PASS tree blocked 14 inconsistent branches in both orders
PASS tree depth 8 and 64 visits allowed; depth 9 and 65 visits refused
PASS missing sibling HTTP 404 blocks direct match; same digest restored, audit identical
```

7 种异常各交换先后顺序一次，覆盖外层与叶子声明冲突、平台字段残缺、重复摘要的错误长度、未知类型、附加制品声明和变体冲突。按路径计数，根深度为 0，最多向下走 8 层，索引与 manifest 合计最多访问 64 次，单份元数据上限 4 MiB。不会自动忽略证明材料或任意制品。未验证层完整性、签名、CPU 指令集兼容性、运行时拉取与启动、真实云仓库或跨仓库垃圾回收。

参考 [OCI 索引与匹配顺序](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)、[描述符](https://github.com/opencontainers/image-spec/blob/v1.1.1/descriptor.md)、[镜像配置](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md)、[Distribution API](https://github.com/opencontainers/distribution-spec/blob/v1.1.1/spec.md) 和 [Distribution 3.0.0 配置](https://github.com/distribution/distribution/blob/v3.0.0/docs/content/about/configuration.md)。

<a id="artifact-review"></a>

## 发布标签指到了报告，为什么平台检查仍会返回 amd64？

**解决什么业务问题？** 交付流水线把应用镜像和批次报告写入同一目标仓库。报告沿用了应用的镜像配置，配置里的系统和架构均符合节点要求。部署步骤如果只核对 config，就可能收到报告的 manifest 摘要。

**建议怎么使用？** 让发布步骤分别记录镜像和报告的仓库、用途与摘要。在部署前对照可信发布记录，从目标仓库按摘要读取元数据。遇到无法确认用途的引用，暂停交接，保留原始摘要，不自动挑下一项或重建。

### 在哪里判断

[检查器](platform_gate.py)中的 `require_image_role` 核查索引或 manifest 正文，`select_direct` 核查扁平索引的直接描述符。按核对范围选择模式。

| 发布条件 | 读取范围及取舍 |
| --- | --- |
| 已知单平台镜像摘要，或只想核对扁平索引选中的平台 | 默认模式读根、所有直接描述符和选中子 manifest，再核对 config。成本较低，其他平台叶子的正文可能没被读到 |
| 要核对整份多平台交付，或怀疑其他分支混有报告 | [全树模式](#tree-audit)按路径检查。遇到未决项即停。多次读取有额外成本，超过深度或访问次数上限仍须人工核对 |

两种模式都对所读索引或 manifest 正文的 `artifactType`、`subject` 和索引子描述符的 `artifactType` 保守处理。`subject` 表示与另一个 manifest 的关联，不能单凭它认定内容是报告。正常镜像描述符也可能声明类型。这里暂停是发布方的复核策略，仓库仍能保存和返回这些对象。

### 复现和核对

在 macOS arm64 准备 Go 1.23.7 或以上、Python 3（开启断言）、curl、tar、shasum 和源码下载网络。从仓库根运行[脚本](verify.sh)。可按[依赖说明](#registry-setup)传入已下载的固定源码归档。

```sh
sh labs/oci-registry-platform-gate/verify.sh
```

[exercise_roles](verify.py) 向真实的临时回环 Registry 写入一个批次差异为 3 的合成 JSON 报告，使用与 amd64 镜像完全相同的 config 描述符。另建只带 `subject` 的关联对象。13 个测试引用包含报告的标签和摘要、关联对象摘要、两种被选中的子 manifest、两种根索引、仅描述符声明类型的普通镜像、只有带类型报告的索引，以及同平台和异平台报告各放首尾两种顺序。

2026-12-16，macOS 26.5 arm64、CPython 3.13.7、Go 1.24.2、Distribution 3.0.0。用同一组输入核对[修改前的检查器](https://github.com/mengxiangsama/middleware-component-lab/blob/2469db2bfde724a3746fa5ad58109689889c8953/labs/oci-registry-platform-gate/platform_gate.py)，默认模式 10 次返回摘要、1 次报缺平台、2 次报多匹配。报告标签直接返回了报告的摘要。原全树模式 13 次均为未决。修复后运行上方脚本应退出 0，并包含以下三行。

```text
PASS role cases=13 x 2 modes: unresolved, exit 1, empty stdout
PASS marker only inside ARM sibling: direct selects AMD64, tree pauses
PASS retag selects image; pinned report still blocked despite identical AMD64 config
```

- 脚本验证了 13 个引用各两种模式。这 26 次检查子命令均退出 1，标准输出为空，标准错误含 `platform unresolved` 和对应字段。流水线应按退出码停止，并清空本次候选输出，避免沿用上次的摘要。
- 另做范围对照。ARM 报告的描述符省略类型标记，只有其正文带标记。查 amd64 时，默认模式返回正确的 amd64 镜像，全树模式暂停。因此需要核对整份索引时应使用 `--tree`。
- 恢复时先从发布记录核准镜像 manifest。将测试标签从报告改回原镜像后，两种模式下，通过该标签和通过原镜像摘要查到的结果一致，按旧报告摘要重试仍被拦截。并发改标签时，后续步骤继续传递已核实的摘要，不重新取标签。

本次只验证元数据交接。未验证无标记制品的内容分类、签名、构建证明真伪、云端仓库、容器拉取或启动。普通镜像也使用合成层。需要检查实际启动时另见[入口执行对照](#entrypoint-linux-exec)。

[OCI manifest](https://github.com/opencontainers/image-spec/blob/v1.1.1/manifest.md) · [索引](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md) · [描述符](https://github.com/opencontainers/image-spec/blob/v1.1.1/descriptor.md) · [Distribution 源码](https://github.com/distribution/distribution/tree/9ed95e7365224025ee89365e12cf128e1f1bf965) · [回到业务场景](../../docs/scenarios/registry-image-platform.md#artifact-review)

<a id="buildkit-pairs"></a>

## 构建后多了两份 unknown/unknown，交接时怎样找到对应的镜像？

**解决什么业务问题？** 两个平台一起发布，目标仓库里却有四个子项。除了 amd64 和 arm64，另两份可能是 BuildKit 附带的构建证明。直接丢弃未知项会漏掉错配。反过来，证明若被误标为 amd64 或复用镜像配置，单看平台会把报告交给部署步骤。

**建议怎么使用？** 先问发布方是否约定每个镜像都附带一份证明清单。明确采用下述扁平格式时，在镜像复制完毕、填写部署参数之前，用 `--buildkit-pairs` 对整批进行结构核对。合格后从 `manifest_digest` 取所选平台的镜像摘要，按 `pairs[].image` 找到对应的 `attestation` 供后续审查。保留根摘要，在可信发布记录、签名、平台限制和拉取试启动都满足项目要求后再发布。

| 上游实际格式 | 选法与取舍 |
| --- | --- |
| 普通镜像，或只知道有不明附加项 | 用默认模式，已知用途标记会使检查暂停。读取到 `vnd.docker.reference.*` 描述符注解或含 in-toto 层的清单时，不交出报告摘要。不能推断未知项一定是证明。 |
| 每个平台一份随附证明，符合下面的约定 | 使用配对模式。它多读取所有报告、配置与声明正文。即使仅选 amd64，另一平台的证明不全也会阻断整批。 |
| 嵌套索引、带 `artifactType` 或 `subject` 的其他格式 | [全树检查](#tree-audit)可用于核对镜像路径。[用途复核](#artifact-review)仍需另查发布记录。这些格式不在配对模式范围内，不能改掉标记强行通过。 |

### 如何检查

[检查器](platform_gate.py)的 `inspect_pairs` 采用比通用 OCI 格式更窄的约定。与发布方核对以下条件。

1. 扁平 OCI 根索引有 2 至 16 个子项。每个镜像有明确且唯一的 OS 与架构组合。每份证明的描述符标为 `unknown/unknown`，`vnd.docker.reference.type` 为 `attestation-manifest`，`vnd.docker.reference.digest` 指向同一根内唯一的镜像 manifest。逐一检查两端，不能按数组位置、config 或层摘要关联。
2. 回读所有清单和配置，核对描述符长度与摘要。按本例的 BuildKit 兼容格式，证明配置也是 `unknown/unknown`，其 DiffID 列表等于 1 至 8 个未压缩声明层的有序摘要。每层都是 `application/vnd.in-toto+json`。逐个读取 Statement v0.1，核对非空的 subject 列表，每个 subject 的摘要都必须是同一镜像的 SHA-256。若层上声明了谓词类型，检查与正文是否一致。重复 JSON 字段拒绝。上游允许 subject 指向内部对象时，需要另行约定。
3. 所有镜像都核对平台、配置、层描述符和 DiffID 数量与格式。每个镜像限定 1 至 16 个小型 OCI tar、gzip 或 zstd 层，单个描述符和响应上限 4 MiB。`--check-layers` 另下载并核对**所选镜像**的[实际层内容](#selected-layers)。其他平台若也要发布，需要逐个选择检查。

### 运行与核对

按[环境准备](#registry-setup)在仓库根运行。第一条命令即会创建临时回环仓库、上传样例并核对退出状态与返回内容。第二条命令另外回归 zstd，需要本机有 zstd 命令。

```sh
sh labs/oci-registry-platform-gate/verify.sh
LAB_VERIFY_ZSTD=1 sh labs/oci-registry-platform-gate/verify.sh
```

若已准备自己的可信回环测试实例，`REGISTRY` 为带端口的 `http://127.0.0.1` 地址，`REPO` 为测试仓库名，`ROOT` 为已核准的索引摘要。下面是[自动验收](verify.py)中调用的只读接口。配对与 `--tree` 互斥。

```sh
python3 -B labs/oci-registry-platform-gate/platform_gate.py \
  "$REGISTRY" "$REPO" "$ROOT" linux/amd64 --buildkit-pairs --check-layers
```

**2026-12-20 实测**　macOS 26.5 arm64、Go 1.24.2、Distribution 3.0.0、Python 3.13.7。真实 Registry 收发合成 OCI 索引、清单、层和声明。原直接检查与全树检查在两组误标输入上均交出了摘要。现在两种模式均暂停。新模式对换序的索引也能按摘要选中正确镜像。

```text
PASS direct/tree block reference markers and in-toto report despite AMD64 config
PASS flat OCI pairs: 2 images, 2 reports, 3 statements, 1 selected layer; reordered ARM OK
PASS 20 pair errors including wrong ARM subject: exit 1, empty stdout
PASS missing ARM statement blocks AMD64; retag does not repair pinned root; bytes restored
```

在 `exercise_pairs` 中核对 `path` 的首尾分别是原根和 amd64 镜像，`pairs` 中两份报告分别有 2 和 1 条声明。第二条声明或同一声明里的第二个 subject 指错镜像、另一平台的配置缺失 rootfs、注解不完整、报告重复等都未交付摘要。另用 Zstandard CLI 1.5.7 回归[压缩层的回读与截断拦截](#selected-zstd-layers)。

失败时退出 1，标准输出为空。整批检查期间只解析一次根引用。若清理与发布并发，保留出错的原根、报告与镜像摘要。实测删除 ARM 声明后请求 amd64 也报 404。改指新的单平台标签无法修复原根，补回原字节后按原根复查，完整返回与首次一致。只读复核可重复执行，内容变更要以新的根重新验收。

此处只检查声明指向的对象。示例没有调用 BuildKit 构建、验证签名或证明来源，没有判定 SBOM 或 provenance 的内容是否真实完整，也未测试云仓库和容器启动。格式依据见 [BuildKit v0.20.2 存储示例](https://github.com/moby/buildkit/blob/v0.20.2/docs/attestations/attestation-storage.md)、[清单写入实现](https://github.com/moby/buildkit/blob/v0.20.2/exporter/containerimage/writer.go)、[Docker 存储说明](https://docs.docker.com/build/metadata/attestations/attestation-storage/)和 [OCI 1.1.1 索引](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)。

<a id="selected-layers"></a>

## 镜像平台和配置都对，为什么拉取第二层仍报 404？

**解决什么业务问题？** 发布流水线能读到目标仓库的索引、amd64 manifest 和 config。清理时第二层被移除，原检查仍返回相同的部署摘要。后来同一个 tag 已能通过检查，固定在旧摘要的节点却仍然取不到文件。

**建议怎么使用？** 在镜像复制完成后、交给部署步骤前，记录目标仓库的根摘要，按实际调度平台回读镜像层。仅需排查架构时，原有元数据检查更省流量。检查嵌套索引时加 `--tree`，再加 `--check-layers` 验证选中的镜像。混合节点要对每种目标平台分别执行。见[场景与取舍](../../docs/scenarios/registry-image-platform.md#selected-layers)。

### 复现与接入

从仓库根目录运行下列命令。依赖见[实验环境](#registry-setup)。脚本只在临时回环仓库中上传、移除、补回自己的合成层并清理实例。

```sh
sh labs/oci-registry-platform-gate/verify.sh
```

已有受信的匿名回环测试仓库时，可直接使用[只读检查器](platform_gate.py)。沿用[前文变量](#tree-audit)，`ROOT` 取发布时保存的目标根摘要。以下示例用于扁平索引或单 manifest。嵌套场景在命令中追加 `--tree`。

```sh
python3 -B labs/oci-registry-platform-gate/platform_gate.py --check-layers "$BASE" "$REPO" "$ROOT" linux/amd64
```

1. `verify` 先确定唯一匹配路径。Distribution 按摘要提供层文件，`verify_layers` 按 manifest 的顺序读每个 blob，核对实际字节数和 SHA-256。对 gzip 层还要解压，再按位置与 config 的 `rootfs.diff_ids` 核对。DiffID 对应未压缩的 tar 字节。改用另一种压缩级别后，DiffID 可以相同，仓库寻址用的摘要却会变。
2. 只在退出码为 0、JSON 的 `audit` 为 `metadata+selected-layers`、`root_digest` 与发布记录一致时读取结果。记下 `manifest_digest`、`config_digest` 和依次列出的 `layers[].digest`、`size`、`diff_id`。两层夹具的第一层是原始 tar，第二层是 gzip。检查器只读，不写仓库或解包到磁盘。
3. 检查失败退出 1，标准输出为空。遇到第二层 404，查标准错误中的根摘要、子 manifest、层序号和 blob 摘要。先核对目标仓库与保留记录。由有权限的发布方按原摘要补回原始字节，再用同一个根摘要重试。只有新内容时，登记新版本并重新验收。层数、顺序或摘要冲突时先核对构建产物，重复请求不能修正不一致的声明。
4. 每次读取只能证明检查时该层可用。部署前还需协调清理策略和保留窗口。即使加了 `--tree`，所有分支都查元数据，只有最终选中的镜像查层内容。其他平台缺层时仍可能通过本平台检查。

### 2026-12-17 本机证据

macOS 26.5 arm64、Python 3.13.7、Go 1.24.2、Distribution 3.0.0。[原版](https://github.com/mengxiangsama/middleware-component-lab/blob/9bf7b0a753a7b540e8ff0746a1795776104c6ec2/labs/oci-registry-platform-gate/platform_gate.py)在第二层 GET 已返回 404 时仍可读到平台信息。运行[新断言](verify.py)中的 `exercise_layers`，直接下载与预取归档两种方式均得到以下输出。

```text
PASS selected layers: tar + gzip, two ordered DiffIDs, direct and nested paths
PASS missing layer 2: metadata still matches, both checks exit 1 with empty stdout; ARM OK
PASS retag with identical DiffIDs cannot repair old root; original bytes restore both paths
PASS layer mismatches=6: count, order, DiffID, size, gzip, media type
PASS layer limits: 4 MiB + 1 after decompression and 18 entries refused
```

移除第二层后，扁平和嵌套索引均能通过原元数据检查，新增检查在两种路径上都拒绝输出摘要。另一条 arm64 分支仍能读到自己的层。重新压缩并改指 tag 后，config 与 DiffID 不变，manifest 和根摘要已改变，旧根仍报 404。补回原始压缩文件后，原根的两份核对结果都和移除前完全一致，新 tag 保持原状。

本实验仅支持 1 至 16 层、SHA-256、OCI tar 和 tar+gzip。每层存储字节和解压后字节各限 4 MiB，超限或其他格式需另行核对。没有校验 tar 内部结构、文件权限、签名或材料来源，未执行容器，未接入云仓库或 Kubernetes。要排查拉取成功后的入口错误，见[入口与 helper](#entrypoint-linux-exec)。

[OCI 层顺序](https://github.com/opencontainers/image-spec/blob/v1.1.1/manifest.md) · [层格式](https://github.com/opencontainers/image-spec/blob/v1.1.1/layer.md) · [DiffID 定义](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md) · [Distribution API](https://github.com/opencontainers/distribution-spec/blob/v1.1.1/spec.md) · [上游删除与重传测试](https://github.com/distribution/distribution/blob/9ed95e7365224025ee89365e12cf128e1f1bf965/registry/handlers/api_test.go)

<a id="entrypoint-linux-exec"></a>

## 架构校验通过，入口或 helper 仍不能执行

**解决什么问题？** 镜像 config 写着 linux/amd64，平台门禁也通过，但运行节点报启动失败。入口脚本可能没被内核识别，也可能已经启动，失败的是 Dockerfile 单独拷入的 helper。

**怎么用？** 将平台门禁与启动门禁分开。发布后先固定目标仓库的 manifest 摘要，再检查那份制品中真实的入口和原生程序。对脚本核对权限、首行和目标根文件系统内的解释器路径；对 ELF 优先检查 `readelf -h` 的 Machine，动态程序另看 `readelf -l` 的解释器和依赖。目标架构的实际容器冒烟测试仍要用部署时相同的入口方式，不能用 `sh main.sh` 代替直接入口。若入口日志出现、随后 helper 失败，修正 helper 的目标架构，不必先重建整个基础镜像。

```sh
sh labs/oci-registry-platform-gate/verify-runtime.sh
```

需 Linux x86_64、未启用跨架构模拟、Python 3、`readelf`、curl、tar、sha256sum。脚本下载并核对 [Distribution v3.0.0 的 Linux amd64 和 arm64 归档](https://github.com/distribution/distribution/releases/tag/v3.0.0)，也可按这个顺序传入两份已下载归档。只读取自己构造的小层，不执行来自任意镜像的内容。

[验证代码](verify_runtime.py)将入口和 helper 装进五个已知文件层，上传真实回环 Registry，并用现有门禁核对 config。按摘要下载并核对层、对照两个已知文件后，在 Linux 主机直接执行。各组的 config 都写 linux/amd64，门禁都通过：

| 夹具 | 实际启动结果 |
| --- | --- |
| LF 入口，amd64 helper | 入口打印启动标记，helper 输出 v3.0.0，退出 0 |
| LF 入口，arm64 helper | 入口已打印；ELF Machine 是 AArch64；直接执行 helper 得 ENOEXEC，入口调用也失败 |
| shebang 为 CRLF | 脚本文件存在，但直接入口是 ENOENT；显式用 /bin/sh 运行这个夹具却能成功 |
| 无 shebang 或无执行权限 | 直接入口分别为 ENOEXEC、EACCES |

2026-12-14 在托管 Debian 13 / Linux 6.18.64 x86_64 / CPython 3.12.16 / Distribution 3.0.0 实测。还跑了原来的平台索引回归。错误码来自 Linux 直接执行；shell、Docker、Kubernetes 报错字符串不一定相同。此实验没有启动容器，不验证镜像内解释器与库、完整多层根文件系统、Canal、真实 ACR/ACK。参考 [execve](https://man7.org/linux/man-pages/man2/execve.2.html)、[Linux 脚本加载](https://github.com/torvalds/linux/blob/v6.12/fs/binfmt_script.c) 与 [Docker 多平台构建](https://docs.docker.com/build/building/multi-platform/)。

<a id="selected-zstd-layers"></a>

## 复制镜像后，zstd 层的摘要和 DiffID 为什么不一样？

**核对目标仓库里的两种不同内容。** Blob 摘要和长度验证实际存储的压缩字节；DiffID 验证解压后原始 tar。图库用 gzip 或 zstd 重新压缩相同层时，DiffID 与 config 可以完全不变，但层摘要和引用它的 manifest/索引会改变。流水线持有旧摘要时，标签改指新索引并不会让旧镜像恢复。只查平台声明时可跳过拉层；需要证明某一固定发布的层可读时必须查完整字节。

在可信隔离 Registry 中按**已批准根摘要**运行原 [`--check-layers`](platform_gate.py)。检查器只支持 Linux/macOS 的回环 Registry；读到 OCI `application/vnd.oci.image.layer.v1.tar+zstd` 时调用本机 zstd。先判目标仓库实际 blob 的长度和 SHA-256；再限制解码内存、时间和输出大小，通过管道计算原始 DiffID，且要求解码正常结束。没有安装 zstd、帧/校验截断、DiffID 不符或超预算一律不输出可部署结果。两个媒体类型不能按扩展名互换。代码不解包路径，也不启动容器。

仓库根运行（Linux x86_64 或原脚本所列 macOS arm64 构建环境，另需 zstd CLI）：

```sh
LAB_VERIFY_ZSTD=1 sh labs/oci-registry-platform-gate/verify.sh
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、CPython 3.12.16、Distribution 3.0.0、Zstandard CLI 1.5.7。[测试](verify.py)用真实发布/回读确认同一 tar 从 gzip 换 zstd 后压缩摘要/子 manifest 改变、config 和 DiffID 不变；完整层成功，截断校验的描述符仍可读但解码失败；把压缩摘要误作 DiffID、解压超 4 MiB 同样拒绝。原小层及索引/制品回归一并运行。最多 16 个小层，压缩输入仍会暂存且最多 4 MiB，未验大层远端流式下载、Docker/ACK 运行、ACR 鉴权、镜像签名或 OSS。

官方资料：[OCI 1.1.1 Layer](https://github.com/opencontainers/image-spec/blob/v1.1.1/layer.md) · [Image config 与 DiffID](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md) · [zstd CLI](https://github.com/facebook/zstd/blob/dev/programs/zstd.1.md)。
