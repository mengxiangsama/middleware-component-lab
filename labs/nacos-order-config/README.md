# Nacos 实时更新订单接单上限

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

脚本用锁定摘要的官方 Nacos 3.3.1 Slim 镜像启动临时单机实例。HTTP 与 gRPC 分别绑定到环回端口 `28848` 与 `29848`，实验容器关闭认证并在测试后移除。镜像启动所需的认证字段由脚本生成一次性值。若端口已被使用，可设置 `NACOS_LAB_HTTP_PORT=38848`，脚本自动为 gRPC 使用 `39848`。Java 客户端用主端口配置地址，gRPC 默认比主端口大 1000。[官方镜像启动说明](https://nacos.io/en/docs/latest/quickstart/quick-start-docker/) · [端口与部署](https://nacos.io/en/docs/latest/manual/admin/deployment/deployment-overview/)

| 操作 | 核对结果 |
| --- | --- |
| 发布初始配置后启动监听 | 订单上限 120，仓库上限 48。当前已接 135 单时，拒绝第 136 单。 |
| 把仓库组改为 30 | 仓库收到回调并更新到 30。订单服务和从 Nacos 复读的订单组仍为 120。 |
| 把订单组改为 180 | 订单收到回调并更新到 180，第 136 单可接单。仓库维持 30。 |

发布成功回执与配置可读分别核对。测试在有界等待内确认两组初始值可读，再注册监听。每次更新等待对应回调处理，并核对服务端复读与接单判断。

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Docker Engine 27.3.1 上，用 Nacos 3.3.1 服务端和同版本 Java SDK 实测。仓库变更 48 至 30 时，订单仍为 120，第 136 单仍被拒绝。订单变更至 180 后，第 136 单可被接收，仓库仍为 30。JUnit 测试通过。

单机实例只用于演练，部署时按环境启用认证并划分配置发布与读取权限。[认证与授权](https://nacos.io/en/docs/latest/guide/user/auth/) · [Nacos 3.3.1](https://github.com/alibaba/nacos/releases/tag/3.3.1)
