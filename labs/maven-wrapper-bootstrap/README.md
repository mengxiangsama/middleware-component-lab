# CI 还没开始跑 Java：分清 Maven 下载、校验和项目构建

**解决什么问题？** GitHub Actions 的 Java 任务显示失败，但其实 `mvnw` 尚未下载好 Maven。可先分辨发行包下载、校验、POM/依赖以及测试四个阶段，不要修改应用代码来处理下载失败。

**怎么使用？** 固定 Wrapper 的 Maven 发行包 URL 和对应的 `distributionSha256Sum`。升级时从可信发布源取得 ZIP，先按 Apache 发布的 SHA-512 核对，再计算 ZIP 的 SHA-256 更新属性。用**新的、独立的** `MAVEN_USER_HOME` 做冷启动检查；通过后再运行验证目标。校验不解决网络故障，也不会对已有解包目录重新做校验。

## 最小运行与结果

Linux、Python 3.11+、Java 17+、curl、unzip 或 JDK jar、sha256sum 以及本机回环网络。默认下载已固定的官方 ZIP；若已经有经验证的同一 ZIP，也可作为参数传给命令，脚本仍核对 SHA-256。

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
