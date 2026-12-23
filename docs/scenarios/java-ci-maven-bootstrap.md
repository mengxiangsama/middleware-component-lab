# Java 构建失败，但 Maven 或测试可能没有开始

**解决什么问题？** CI 的 Java 检查红了，日志在 Maven Wrapper 下载或验包阶段就停了。它不能证明某个 Java 测试失败；反过来，只看到 Maven 版本也不能证明本次重新核对了发行包。

**建议怎么使用？** 首先定位日志最后成功的步骤。下载层先恢复可信发行源可达性并校验固定 ZIP；冷启动过了，再处理 POM、依赖或测试。不把更新 Java 代码、清整个 Maven 缓存或换成未固定版本当作首选。

| 发生在哪一步 | 接入与验证 |
| --- | --- |
| Wrapper 下载或固定摘要不符 | 看日志中的下载 URL、网络/HTTP 错误、SHA-256 提示。先在同一 runner 用一次性 `MAVEN_USER_HOME` 测 `./mvnw -v`。若受公司网络限制，用可信且保留同一发行包摘要的镜像；镜像未在本例实测。 |
| 构建机已有批准的 ZIP 或发行包下载 403 | [预置原包与离线验收](#approved-zip)区分下载权限、发行包校验、插件准备和实际测试。 |
| Maven 已启动，但读 POM / 解析依赖失败 | 区分项目模型和依赖解析。先核对 checkout、有效 POM 和依赖仓库，再查测试；下载 Wrapper 和 Java 依赖是两件事。 |
| 测试报告真实失败 | 找到运行的测试及断言失败，再修改；[离线重跑](#approved-zip)另有实际商品导入测试与报告核对。 |

对照命令与证据：[真实 Wrapper 3.3.4 冷/热启动、HTTP 503 和 POM 故障](../../labs/maven-wrapper-bootstrap/README.md) · [验证代码](../../labs/maven-wrapper-bootstrap/verify.py)。已有的解包缓存命中按 URL 位置判断，不会重新校验新期望摘要；单独缓存时要把摘要纳入身份，不能删共享依赖目录碰运气。参见[Maven Wrapper 组件说明](../components/docker-build.md)。

<a id="ci-download-retry"></a>

## 间歇下载失败：只给发行包下载重试

如果依赖缓存命中却仍下载失败，不必重跑整套 Verify。用同一固定 URL 和 SHA-256 将下载、核验、解包放在独立 setup 步骤；临时 HTTP 超时可有限重试，404、SHA 错配、解包失败直接报错。将已核验的 Maven 加入同一个 runner 的下一步 PATH，再只执行一次项目 Verify。[可运行教程](../../labs/maven-wrapper-bootstrap/README.md#ci-download-retry) · [安装脚本](../../scripts/ci-maven-bootstrap.sh) · [对照验证](../../labs/maven-wrapper-bootstrap/verify_ci.py)。

<a id="central-429-archive"></a>

## 依赖缓存明明命中，Maven Central 仍连续 429

若失败在 `Bootstrap pinned Maven` 而非 Verify，让安装脚本对固定的标准 Maven 3 Central 发布 URL 有限重试。最后仍是 429 才切换 [Apache 官方归档中的同版本 ZIP](../../labs/maven-wrapper-bootstrap/README.md#central-429-archive)，两条路径都使用 Wrapper 中**同一个固定 SHA-256**。坏摘要不回退，404 不回退，自定义镜像不换源。真实测试日志出现 429 并不等于 Java 断言失败；独立的 Maven 依赖仓库错误不使用这条回退。归档显示 HTTP 200 但未收齐 ZIP 时仍是下载失败：本仓库给归档单次 65 秒，不再重复 30 秒尝试；[回环慢传与截断对照](../../labs/maven-wrapper-bootstrap/README.md#central-429-archive)验证前者能继续启动真实 Maven，后者不会得到可执行路径。

<a id="approved-zip"></a>

## Maven 下载 403，给构建机放好 ZIP 就能离线验收商品导入吗？

**先核对哪一步失败。** 发行包下载 403 时应查访问权限与发布策略，不能套用 429 的归档回退。能使用批准的在线源时保留现有下载方式。构建节点已获准使用预置原包时，在项目 Verify 前给[安装脚本](../../scripts/ci-maven-bootstrap.sh)显式传入第三参数，即原版 ZIP 的绝对路径。仍用 Wrapper 配置的固定摘要核对本次私有副本。坏包直接失败，纠正后再安装，不能沿用上次的解包路径。

**能启动 Maven 仍可能缺构建插件。** 预置 ZIP 解决 Maven 本体的分发。离线跑 Java 测试还要事先备齐匹配该项目和目标的插件、依赖。每轮使用独立安装目录、工作树和依赖库副本。测试确已执行应查本次 Surefire 报告里的用例、失败和跳过数。

从仓库根执行 `python3 -B labs/maven-wrapper-bootstrap/verify_preloaded.py "$APPROVED_MAVEN_ZIP"`。需要 Python 3.11+、JDK 17、sh、cp、sha256sum、unzip 和批准的官方包，**中间准备步骤需联网**。[接入命令与实测](../../labs/maven-wrapper-bootstrap/README.md#approved-zip) · [403 与预置包对照](../../labs/maven-wrapper-bootstrap/verify_ci.py) · [空库、准备与离线重建](../../labs/maven-wrapper-bootstrap/verify_preloaded.py) · [导入测试](../../labs/jsoup-supplier-catalog/src/test/java/io/github/middlewarelab/jsoup/SupplierCatalogTest.java)。

2026-12-20，macOS arm64、JDK 17.0.16、Maven 3.9.11 与 jsoup 1.24.1。空库离线缺 clean 插件，未生成报告。准备依赖后换新工程和安装目录，离线重跑两项均通过，核对两件商品价格、目录范围和描述清洗。本机回环 403 一次即停，显式预置包安装不调用 curl。未切换仓库 Actions 的在线配置，未验证物理断网、跨机搬运或全仓离线测试。
