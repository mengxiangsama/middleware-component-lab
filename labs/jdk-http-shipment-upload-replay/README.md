# JDK HttpClient：重发发货 CSV 必须重发同一份内容

**解决什么问题？** 仓库上传发货清单，服务已登记东仓运单 `000042` 的 2 件货，但上传方收到 503。按原批次号重发时，如果复用已经读完的流，第二次可能发送 0 字节；如果按原路径重新开流，期间被换成同样大小的西仓表，也会发错票。检查批次号或文件大小不能代替检查原始内容。

**怎么使用？** 业务允许按原批次号重放时，先固定该批次的原始字节。小表在明确大小上限后可一次性读入独占、不再变动的数组；较大文件应固定不可变的暂存对象版本，每次发送重新开流，从头读取同一份对象。接口收到同号同内容返回原登记回执；同号异内容拒绝，不覆盖已登记数据。

## 最小接入

客户端使用 JDK 21 自带的 `java.net.http`，无 Maven 依赖。示例服务使用 JDK 自带的 `jdk.httpserver`，实际走 127.0.0.1 上的 HTTP/1.1。示例纯 CSV 请求体，不使用 multipart。

1. 在上传入口校验文件与大小，生成一个逻辑批次号。在首次发送前把这批的原始 UTF-8 CSV 固定下来。若要跨进程重试，持久记录批次号、可信的对象版本和状态，不仅是一个可被替换的文件路径。
2. 小表用 `BodyPublishers.ofByteArray(snapshot)`；如果需要流式发送，用 `BodyPublishers.ofInputStream(() -> new ByteArrayInputStream(snapshot))` 展示每次新流。大表把这里的新流替换成对已固定版本的开流，不是对工作目录同名文件的重读。拿不到原件就停止，不用新表顶上。
3. 展示的服务只在内存登记回执。实际接入在可靠事务里绑定认证账户、批次号、已验原件和业务登记；先保留回执，再把它返回给调用方。接口没有明确重放保证时，优先按原号查状态，不把任意 503 当成允许重试。冲突时停止自动重试，核对原件，不换号绕过。参见 [POI + MySQL 登记](../poi-shipment-literal-id/README.md#mysql-import)，那里验证的是另一层，不是本实验的联调结果。

在仓库根执行（Linux，JDK 21、GNU `timeout`）：

```sh
sh labs/jdk-http-shipment-upload-replay/verify.sh
```

## 核对结果

2026-12-24 在托管 Debian 13 x86_64、OpenJDK 21.0.13.1 实跑 [Verify.java](Verify.java)。第一发实际把 41 字节读进服务，登记东仓 `000042` 两件后故意返回 503，再用同一请求对象显式发送一次。没有改变 JDK 内建重试配置。

| 请求体来源 | 第二发到达服务的字节 / 状态 | 实际业务结果 |
| --- | --- | --- |
| Supplier 两次交出同一个流 | 0 / 409 | 原票仍在，未新增 |
| Supplier 每次打开同一路径，期间同长度换表 | 西仓 `000088` 的 41 / 409 | 原票仍在，没有登记西仓 |
| Supplier 每次对固定字节新开流 | 东仓 `000042` 的 41 / 200 | 返回原回执，累计仅登记一次 |
| 固定数组的 `ofByteArray` | 东仓 `000042` 的 41 / 200 | 返回原回执，累计仅登记一次 |

每组用不同批次号，服务侧逐字节比对实际请求与登记值，不以客户端状态或总件数代替。脚本创建并移除本轮临时 CSV，停止回环服务，无 JAR、容器镜像或共享依赖改动。未验证代理丢包、自动重试、并发、持久化回执、对象存储、XLSX/multipart 或真实仓库接口。

官方资料：[JDK 21 BodyPublishers API](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpRequest.BodyPublishers.html#ofInputStream(java.util.function.Supplier))（请求体不缓存，由 Supplier 提供后续流）。
