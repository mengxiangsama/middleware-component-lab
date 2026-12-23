# CI 还没开始跑 Java：分清 Maven 下载、校验和项目构建

**解决什么问题？** GitHub Actions 的 Java 任务显示失败，但其实 `mvnw` 尚未下载好 Maven。可先分辨发行包下载、校验、POM/依赖以及测试四个阶段，不要修改应用代码来处理下载失败。

**怎么使用？** 固定 Wrapper 的 Maven 发行包 URL 和对应的 `distributionSha256Sum`。升级时从可信发布源取得 ZIP，先按 Apache 发布的 SHA-512 核对，再计算 ZIP 的 SHA-256 更新属性。用**新的、独立的** `MAVEN_USER_HOME` 做冷启动检查；通过后再运行验证目标。校验不解决网络故障，也不会对已有解包目录重新做校验。

若安装机没有发行包下载权限，先看[预置原包与离线项目验收](#approved-zip)。

## 最小运行与结果

Linux 或 macOS、Python 3.11+、Java 17+、curl、unzip 或 JDK jar、sha256sum 以及本机回环网络。默认下载已固定的官方 ZIP；若已经有经验证的同一 ZIP，也可作为参数传给命令，脚本仍核对 SHA-256。

```sh
python3 -B labs/maven-wrapper-bootstrap/verify.py
```

[实验源码](verify.py)复制仓库的真实 `mvnw` 到临时工作区，用本机 HTTP 提供官方 Maven 3.9.11 ZIP，独立隔离 Wrapper 解包目录和依赖库。

| 环节或对照 | 实测结果 |
| --- | --- |
| 冷启动，HTTP 503 | Wrapper 退出，未安装发行包、未启动 Maven，更没开始 Java 测试。 |
| 冷启动，同一官方 ZIP、期望摘要写错 | Wrapper 在解包前拒绝，未安装 Maven。 |
| 冷启动，正确摘要 | 实际启动 Maven 3.9.11。随后有效小 POM 离线 `validate` 成功，故意截断 POM 失败于 Maven 建模阶段。 |
| 同一 URL，已解包缓存只改期望摘要 | Wrapper 仍启动现有 Maven，不重新下载。已显示版本不是重新验包的证据。 |

实际项目可以在 CI 先单独运行 `./mvnw -v`，再执行 `./mvnw -B verify`，日志更容易区分阶段。诊断时用一次性目录做冷启动，或在流水线为 Wrapper 单独分配缓存空间；若明确缓存 Wrapper 解包目录，缓存身份至少应含发行 URL、固定摘要及 Wrapper 脚本版本，不回退到旧摘要的目录。GitHub Actions 的 [setup-java v4 Maven 缓存](https://github.com/actions/setup-java/blob/v4/src/cache.ts#L21-L27)默认缓存 `~/.m2/repository`，不是 Maven 发行包的 `wrapper/dists`。不要为此清空共享依赖缓存。若日志显示 Maven 已启动，接着分辨 POM/依赖失败和测试实际失败，而不是只看红色状态。

**验证范围：** 2026-12-12 03:00 北京时间，OpenAI 托管 Debian 13 x86_64、Python 3.12.16、OpenJDK 21.0.13.1、真实 Maven Wrapper 3.3.4 和 Maven 3.9.11。根目录 Wrapper 在独立空目录也用官方 URL 冷启动成功。HTTP 503 由本机夹具产生，不是 GitHub Actions 的具体失败原因；小 POM 不编译、不跑 Java 测试。未变更 CI workflow、未实测 Windows/代理或企业镜像。参考 [Wrapper 官方文档](https://maven.apache.org/tools/wrapper/) · [3.3.4 源码](https://github.com/apache/maven-wrapper/tree/maven-wrapper-3.3.4) · [3.9.11 发布摘要](https://archive.apache.org/dist/maven/maven-3/3.9.11/binaries/apache-maven-3.9.11-bin.zip.sha512)。

<a id="ci-download-retry"></a>

## CI：仅重试下载 Maven 本体，项目 Verify 不重试

**解决什么问题？** 依赖缓存已恢复，但第一次获取 Maven 发行包失败，整条 CI 红了。与此不同，Maven 已经开始的 POM、依赖和测试错误必须原样显示，不能被重试或降级掩盖。

**建议怎么使用？** 把发行包安装和项目 Verify 分成两个步骤。同一份 Wrapper 配置指定 URL 和 SHA-256。本仓库 [CI 安装步骤](../../.github/workflows/ci.yml)调用[安装脚本](../../scripts/ci-maven-bootstrap.sh)；它只在 runner 独立临时目录下载，普通 curl 暂时错误有限重试（首试加最多两次），固定摘要通过才解包。校验错、HTTP 404、解包错立即失败，不走不固定的替代源。下个步骤调用已核验的 `mvn --batch-mode verify` 一次，保留原有 Maven 依赖缓存。开发者本地 `./mvnw` 不变；此方案不将已解包 Maven 放入共享缓存。

```sh
# Linux 临时工作区，JDK 17+、curl、unzip、sha256sum
scratch=$(mktemp -d)
maven_bin=$(sh scripts/ci-maven-bootstrap.sh .mvn/wrapper/maven-wrapper.properties "$scratch")
"$maven_bin/mvn" --version
"$maven_bin/mvn" --batch-mode verify
```

在 GitHub Actions 中上一步把通过版本检查的目录写入 `GITHUB_PATH`。如果失败在 Bootstrap，看发行源和摘要；如果失败在 Verify，看的是项目模型、依赖或测试，不是重新下载 Maven。没有固定的可信源、重复超时或网络策略不允许时应保留失败并排查。

[验证脚本](verify_ci.py)接受用 Wrapper 配置所指定的官方 ZIP，在临时回环 HTTP 上对照 503 连续两次后恢复、持续 503、404、摘要错误和缺失摘要。成功路径实际启动 Maven，单独调用坏 POM 的 Verify 得到非零；失败的安装不给可执行目录。也保留上面的 Wrapper 原始回归。不要使用线上凭据或供其他任务使用的目录复现。

[Apache Maven Wrapper](https://maven.apache.org/wrapper/) · [curl --retry](https://curl.se/docs/manpage.html#--retry) · [GitHub Actions GITHUB_PATH](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-system-path)。

<a id="central-429-archive"></a>

## Maven Central 一直返回 429：同版本、同摘要，改从 Apache Archive 取发行包

**解决什么问题？** GitHub Actions 的依赖缓存命中，`Bootstrap pinned Maven` 仍因 Maven Central 连续限流失败。Java 测试一步都没开始。

**建议怎么使用？** 只在标准 Maven Central URL 的 Maven 3 正式发行包经过有限重试，**最终仍返回 HTTP 429** 时，转到 Apache 官方归档的同版本 ZIP。只换下载地址，不换 Maven 版本、文件名或配置里固定的 SHA-256。检查失败直接退出，不解包、不发布 PATH。这样是为发行包多一个可信来源，不是给 Maven 依赖仓库换镜像。

| 下载阶段看到什么 | 安装脚本的动作 |
| --- | --- |
| 标准 Central 首试及两次重试都 429 | 停止尝试 Central，按固定规则转到 Apache Archive，只试一次，传输最多 65 秒 |
| Apache Archive 发来的内容摘要不符、回 429、连接中断或传输超时 | 失败，无可执行路径；不再切换地址，不使用旧解包结果 |
| Central 的 404／摘要错误，或自定义镜像返回 429 | 不触发归档回退，保留错误供排查 |
| 安装已完成，随后 Verify 报错 | 发行包不重下；看 POM、依赖解析或真正的测试报告 |

仍执行[上面的 CI 命令](#ci-download-retry)，无需改 Wrapper properties。手动复现（准备官方 Maven ZIP 文件）：

```sh
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
curl -fLsS https://archive.apache.org/dist/maven/maven-3/3.9.11/binaries/apache-maven-3.9.11-bin.zip \
  -o "$scratch/apache-maven-3.9.11-bin.zip"
python3 -B labs/maven-wrapper-bootstrap/verify_ci.py "$scratch/apache-maven-3.9.11-bin.zip"
```

示例只清理自己的临时目录。默认本地 `./mvnw` 行为不变。企业网络若不允许归档站或只允许自建制品库，应保留原报错、修复批准的供应源，不把任意镜像加成回退。

**实测（2026-12-13）**：Debian 13 x86_64、JDK 21、CPython 3.12、真实 curl 与 Maven 3.9.11。直接下载的 Central 和官方归档 ZIP 均匹配项目的同一固定 SHA-256。回环测试把两个确定的 URL 映射到测试端点，真实发出请求：三次 429 后归档 200，真实 Maven 启动；归档坏包、归档连续 429、Central 404 和坏摘要、自定义镜像 429 均不输出可执行目录。坏 POM 仍单独失败。线上 429 来自 GitHub Actions 历史日志，归档回退分支用回环复现，不宣称归档服务器可用率或真实限流必能恢复。

**2026-12-23：归档返回 200 不代表 ZIP 下完了。** [这次 Actions 日志](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/51234755317/job/158256486343)显示 Central 三次 429 后，归档收到 9,151,946 / 9,278,421 字节即达到旧的 30 秒上限；重试也未完成，Verify 跳过。保留 Central 每次 30 秒、重试启动窗口 50 秒，改为给归档单独一次 65 秒，换掉归档的短超时重试。按 [curl 重试窗口语义](https://curl.se/docs/manpage.html#--retry-max-time)，下载预算约为 50 + 30 + 65 = 145 秒，给 3 分钟步骤的验包、解包和版本检查留约 35 秒；这不是 runner 耗时保证。

**本轮回归：** OpenAI 托管云电脑，Linux x86_64、JDK 21.0.13.1、Python 3.12.16、curl 8.14.1，使用与项目固定摘要一致的官方 Maven 3.9.11 ZIP。上述命令将两个发行 URL 映射到回环 HTTP：Central 三次 429 后，归档发半个包并暂停 32 秒，再继续发送，真实 curl 一次下载完成，真实 Maven 打印 3.9.11。截断的 HTTP 200、摘要不符和单次归档 429 均无可执行路径、无残留安装。本轮验证的是发行包阶段及独立坏 POM 对照，不是 GitHub 出口性能、全仓 Verify 或业务测试。

参考 [Apache Maven 3.9.11 官方归档](https://archive.apache.org/dist/maven/maven-3/3.9.11/binaries/)、[Maven 3.9.11 发布说明](https://maven.apache.org/docs/3.9.11/release-notes.html)、[curl 的 HTTP 重试](https://curl.se/docs/manpage.html#--retry)及 [HTTP 响应状态输出](https://curl.se/docs/manpage.html#--write-out)。

<a id="approved-zip"></a>

## 下载返回 403，构建机已有批准的 Maven ZIP，能直接跑商品导入测试吗？

**解决什么业务问题？** 供应商目录导入改版，发布前需要核对 SKU、价格和展示内容。构建机拿不到 Maven 发行包，或者已经拿到原包却仍然跑不了测试。需要分清失败在安装 Maven、解析构建插件和依赖，还是目录导入断言。

**建议怎么使用？** 能访问批准发行源时沿用两参数安装。收到 403 先核实访问策略，脚本不会自动改用归档站。组织已批准分发固定 ZIP、构建机没有下载权限时，显式提供同一发行包的绝对路径。只预置发行包仍可能缺少构建插件和项目依赖。不要复用上次留下的解包目录来判断本次是否验包。

### 在项目的准备步骤接入

配置沿用 [.mvn/wrapper/maven-wrapper.properties](../../.mvn/wrapper/maven-wrapper.properties) 的标准发行 URL 和固定 `distributionSha256Sum`。受信任的准备流程交付原版 `apache-maven-3.9.11-bin.zip`，保护配置和归档来源。不要照着失败包改期望摘要。下例从仓库根执行，`APPROVED_MAVEN_ZIP` 由构建系统指定，`RUNNER_TEMP` 是本次作业专用的绝对临时目录。需要 JDK 17、sh、cp、sha256sum 和 unzip。

```sh
set -eu
maven_bin=$(sh scripts/ci-maven-bootstrap.sh .mvn/wrapper/maven-wrapper.properties \
  "${RUNNER_TEMP:?}" "${APPROVED_MAVEN_ZIP:?}")
"$maven_bin/mvn" --version
```

- [安装脚本](../../scripts/ci-maven-bootstrap.sh)将源文件复制到本次独占目录，校验和解压都只读这一份副本。省略第三参数才走原下载流程。明确传空、相对路径、目录、文件缺失或摘要不符均失败，无可执行路径，不联网补包。
- 仅成功时将本次返回的目录交给下一步。不同任务使用各自的安装目录，不共享解包树。失败先修复来源或重新交付批准的原文件，再从新目录开始。旧安装不会因本次失败被删除，也不要让流水线沿用它。成功目录在作业结束后由创建它的作业回收。
- 下游若要求离线，须事先按目标 JDK、POM、配置与目标任务准备可信的插件和依赖，使用独立可写副本。下面的实验只复用一次运行内的私有依赖库。依赖缺失时回到准备阶段，业务断言失败时保留测试报告排查，均无需自动重装 Maven。本仓库 Actions 仍用两参数在线入口。

### 怎样区分安装成功和业务测试通过

需要 Python 3.11+、curl 和上述工具。传入批准的原版 ZIP。前两个命令使用回环 HTTP 做故障对照。**第三个命令的中间一步会访问 Maven Central**，应在允许下载公开依赖的验证机运行，使用空 settings 和临时依赖库。三个命令互相独立。

```sh
python3 -B labs/maven-wrapper-bootstrap/verify.py "${APPROVED_MAVEN_ZIP:?}"
python3 -B labs/maven-wrapper-bootstrap/verify_ci.py "${APPROVED_MAVEN_ZIP:?}"
python3 -B labs/maven-wrapper-bootstrap/verify_preloaded.py "${APPROVED_MAVEN_ZIP:?}"
```

[第三个程序](verify_preloaded.py)每阶段重新安装同一 ZIP，复制[供应商目录示例](../jsoup-supplier-catalog/README.md)的 POM 和源码到新目录，切换到独立用户目录。三次使用同一个临时 `-Dmaven.repo.local`。核对 [JUnit 断言](../jsoup-supplier-catalog/src/test/java/io/github/middlewarelab/jsoup/SupplierCatalogTest.java)和本阶段新生成的 Surefire XML，排除残留结果。

| 阶段 | Maven 目标和可核对结果 |
| --- | --- |
| empty | Maven 3.9.11 已启动。空依赖库执行 `-C -o clean test` 缺少 `maven-clean-plugin`，没有测试报告 |
| prepare | 允许联网执行 `-C clean test`。两项测试通过，跳过 0 项 |
| offline | 使用新安装和新工程执行 `-C -o clean test`。同两项通过。报告保留 CRATE-42 的 29.90、PAD-08 的 8.05，排除侧栏广告，并校验描述格式和链接 |

2026-12-20，macOS 26.5 arm64、OpenJDK 17.0.16、Python 3.13.7、curl 8.7.1、Wrapper 3.3.4、Maven 3.9.11、jsoup 1.24.1、JUnit Jupiter 5.12.2、Surefire 3.5.6。官方 ZIP 与仓库固定摘要一致。[安装分支断言](verify_ci.py)记录 403 单次失败，429、503 与原有校验回归通过。显式传入本地包的整个对照组调用 curl 零次。变更期望摘要、损坏副本及四种路径错误全部被拒。重新交付原包后得到新安装目录。三个验证入口均拒绝关闭断言的优化模式。

[上次 CI 的下载失败](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/50554766764/job/155991594751)发生在 Maven 引导步骤，HTTP 403 后 Verify 跳过。[同一提交重跑](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/50554766764/job/155992102321)成功。这两次使用原在线流程，不能推断拒绝原因。403 分支由本机回环服务复现。离线验收限定为 Maven 的 `-o` 行为，未做物理断网、依赖库跨机复制、企业代理或全仓离线构建。HTML 来自本地合成目录，未接供应商网站。

参考 [Maven 3.9.11 命令参数](https://maven.apache.org/ref/3.9.11/maven-embedder/cli.html) · [Maven 构建阶段](https://maven.apache.org/guides/introduction/introduction-to-the-lifecycle.html) · [Surefire 测试报告](https://maven.apache.org/surefire/maven-surefire-plugin/) · [Wrapper 固定发行包](https://maven.apache.org/wrapper/)。
