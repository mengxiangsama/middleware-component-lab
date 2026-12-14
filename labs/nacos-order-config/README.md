# Nacos 实时更新订单接单上限

本模块也验证[活动金额提示的监听、拒绝与恢复](#promotion-listener)。两项测试共用隔离实例，各自使用独立配置。

## 在项目中解决什么问题

促销期间，运营需要调整每分钟的接单上限。把阈值发布到 Nacos，订单服务监听配置变更并更新本地决策。仓库服务可以用同一个 Data ID，通过另一组保存自己的上限。业务服务在线收到新值后，下一次接单判断即使用新上限。[Nacos 配置模型](https://nacos.io/en/docs/latest/manual/user/config/overview/)

`配置发布方 → Nacos → Java Listener → 本地接单判断`

## 怎么使用

1. 发布 `order-admission.properties`。本例使用 public 命名空间，同一个 Data ID 下的 `ORDER_SERVICE` 和 `WAREHOUSE_SERVICE` 分别发布 `maxOrdersPerMinute=120` 和 `maxOrdersPerMinute=48`。配置以命名空间、Group 和 Data ID 定位。[发布、读取与监听](https://nacos.io/en/docs/latest/manual/user/config/publish-query-listen/)
2. Java 项目引入 `com.alibaba.nacos:nacos-client:3.3.1`。订单服务用 `getConfigAndSignListener(dataId, group, timeoutMs, listener)` 获取初始值并注册监听。回调收到配置后，先解析并校验上限，再更新线程安全的本地状态。请求线程可直接读取当前值做判断。[Java SDK 配置 API](https://nacos.io/en/docs/latest/manual/user/java-sdk/usage/#36-listen-for-configuration-changes-while-querying)
3. 用独立的发布端修改配置。应用日志记录收到的上限，在压测或验证环境检查一次真实业务判断。测试用固定的已接单数量模拟同一分钟的调用。[Java 实验代码](src/test/java/io/github/mengxiangsama/nacos/OrderAdmissionTest.java)

## 怎么运行和验证

需要 JDK 17、Docker、curl、OpenSSL 和可下载 Maven 依赖的网络。在仓库根目录执行以下命令。

```sh
sh labs/nacos-order-config/verify.sh
```

未指定发行包时，脚本用锁定摘要的官方 Nacos 3.3.1 Slim 镜像启动临时单机实例。HTTP 与 gRPC 分别绑定到环回端口 `28848` 与 `29848`，实验容器关闭认证并在测试后移除。镜像启动所需的认证字段由脚本生成一次性值。若端口已被使用，可设置 `NACOS_LAB_HTTP_PORT=38848`，脚本自动为 gRPC 使用 `39848`。Java 客户端用主端口配置地址，gRPC 默认比主端口大 1000。[官方镜像启动说明](https://nacos.io/en/docs/latest/quickstart/quick-start-docker/) · [端口与部署](https://nacos.io/en/docs/latest/manual/admin/deployment/deployment-overview/)

| 操作 | 核对结果 |
| --- | --- |
| 发布初始配置后启动监听 | 订单上限 120，仓库上限 48。当前已接 135 单时，拒绝第 136 单。 |
| 把仓库组改为 30 | 仓库收到回调并更新到 30。订单服务和从 Nacos 复读的订单组仍为 120。 |
| 把订单组改为 180 | 订单收到回调并更新到 180，第 136 单可接单。仓库维持 30。 |

发布成功回执与配置可读分别核对。测试在有界等待内确认两组初始值可读，再注册监听。每次更新等待对应回调处理，并核对服务端复读与接单判断。

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Docker Engine 27.3.1 上，用 Nacos 3.3.1 服务端和同版本 Java SDK 实测。仓库变更 48 至 30 时，订单仍为 120，第 136 单仍被拒绝。订单变更至 180 后，第 136 单可被接收，仓库仍为 30。JUnit 测试通过。

单机实例只用于演练，部署时按环境启用认证并划分配置发布与读取权限。[认证与授权](https://nacos.io/en/docs/latest/guide/user/auth/) · [Nacos 3.3.1](https://github.com/alibaba/nacos/releases/tag/3.3.1)

<a id="promotion-listener"></a>

## 活动文案发布后，为什么页面还在显示上一版？

**解决什么问题？** Nacos 已保存一份新文案。横幅合法，详情却漏了“还差多少”。目标是两处继续显示上一份完整内容，修好以后通过原订阅一起更新。不能让旧版重发或同版改稿覆盖已生效的修正版。

**建议怎么用？** 已有 Nacos 的 Java 服务，在配置回调里校验并切换整份文案。启动和变更都经过同一个入口。配置中心负责分发，应用负责决定能否展示。普通请求只读一次进程内快照，门槛和剩余金额仍由业务计算。若只随应用发版，可单独使用 [JDK 语言包校验器](../jdk-localized-template-reload/README.md)，省去配置订阅和版本协调。

### 接入点

1. 复用 [Maven 配置](pom.xml) 的 `com.alibaba.nacos:nacos-client:3.3.1` 和 [`Verify.Templates`](../jdk-localized-template-reload/Verify.java)。例程用 public 命名空间、`PROMOTION_ID` 组、`promotion-id-ID.properties`。首行是发布方给出的正整数版本，使用 LF 换行。正文只允许两个不同键。示例载荷如下。

```properties
revision=3
banner=E Sisa {3,number,#,##0.00}, minimum {2,number,#,##0.00}, {0} sampai {1}
detail=F Sisa {3,number,#,##0.00}, minimum {2,number,#,##0.00}, {0} sampai {1}
```

2. [`PromotionTemplateTest`](src/test/java/PromotionTemplateTest.java) 用 `getConfigAndSignListener` 取得初值并订阅。`Subscription.install` 串行比较当前已通过版本和候选值，在独立对象中验证两条文案，通过后一次替换引用。`render` 按本次请求填入起止时间和两个 BigDecimal。没有有效快照返回空映射，页面应隐藏提示。例程中记录回调的队列只用于断言。
3. 同一已生效版本要求全文一致，哪怕只改空格也视为冲突。小于当前版的通知忽略。坏版本不推进生效版本。修复或业务回滚时，把核准正文用更大的版本号重发。发布端应协调分配版本，并分别观察发布结果、应用接受结果和渲染内容。

### 复跑与判定

本次用官方发行包和本地已有的 `eclipse-temurin:17-jre` 镜像。另需 JDK 17、Docker、curl、OpenSSL、gzip 和 Maven 依赖下载网络。从仓库根执行，端口冲突时改选一对相差 1000 的空闲端口。脚本核对 [Nacos 3.3.1 发布页](https://github.com/alibaba/nacos/releases/tag/3.3.1) 的 SHA-256，在一次性容器内展开，仅向本机回环映射主端口和 gRPC。认证仅在隔离实例关闭。

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'rm -f "$work/nacos.tar.gz" && rmdir "$work"' EXIT
  curl -fLsS https://github.com/alibaba/nacos/releases/download/3.3.1/nacos-server-3.3.1.tar.gz -o "$work/nacos.tar.gz"
  NACOS_LAB_ARCHIVE="$work/nacos.tar.gz" NACOS_LAB_HTTP_PORT=28848 sh labs/nacos-order-config/verify.sh
)
```

2026-12-14，macOS 26.5 arm64、Docker Desktop 27.3.1、Linux arm64 容器、JDK 17.0.16、Maven 3.9.11、Nacos Server 和 Java SDK 3.3.1。本轮仅使用发行包路径，未复跑默认 Slim 镜像路径。三次全新实例中，每次发布先检查返回值并通过 SDK 读回全文，再等目标回调，最后核对横幅和详情。输出应包括以下各行，原有接单上限测试也须通过。

```text
PASS Nacos v2 readable, detail missing remaining amount: both v1 texts kept; fresh view empty
PASS Nacos v3 applied to both listeners: E Sisa 0,00, minimum 2.000,00, 10:00 sampai 20:00
PASS v1 / conflicting v3 / duplicate key v4 / original v3: OLD / CONFLICT / INVALID / REPLAY
PASS both live views kept v3; reader without history accepted republished v1
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
```

**如何解释结果**　v2 少一个金额，原订阅仍用 v1，新订阅没有可展示的内容。v3 修复后两边都能展示完整文案，换一笔订单仍能显示 `2.000,00` 和 `0,00`。重新发布 v1、同号不同正文的 v3、重复详情键的 v4、原文 v3，两处均保留已接受的 v3 快照。

**重要边界**　服务端重新出现 v1 时，没有历史的读取对象会接受 v1。进程内版本比较无法让所有实例在重启后防倒退。需要这一保证时，发布方应拦截回退，或另行持久化和核实最后通过的版本与正文。本次在同一 JVM 和同一个订阅客户端上使用两个监听器，另用新对象读回旧配置。逐次重发旧版本只验证内容比较，未验证真实网络乱序、进程重启、多实例同步切换、真实活动资格或前端页面。

[业务选型](../../docs/scenarios/localized-promotion-template.md#nacos-listener) · [Java SDK](https://nacos.io/en/docs/latest/manual/user/java-sdk/usage/) · [3.3.1 接口](https://github.com/alibaba/nacos/blob/3.3.1/api/src/main/java/com/alibaba/nacos/api/config/ConfigService.java) · [官方示例](https://github.com/alibaba/nacos/blob/3.3.1/example/src/main/java/com/alibaba/nacos/example/ConfigExample.java)
