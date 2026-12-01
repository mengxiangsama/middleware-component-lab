# Jib Maven + OCI 分层镜像构建

## 在项目中解决什么问题

订单应用常只改 Java 业务代码，依赖和运行环境保持一致。用 Jib 可以从 Maven 直接导出 OCI 镜像归档，把依赖和编译后的类分层。构建产物可交给后续发布步骤，CI 也可以用摘要确认同一份输入的产物一致，并检查哪些层随改动变化。

## 怎么使用

1. 在 Java 17 项目的 POM 中加入 `com.google.cloud.tools:jib-maven-plugin:3.5.2`。配置应用入口、目标镜像名称、OCI 格式和基础镜像。实验固定 Distroless Java 17 的 Linux ARM64 镜像摘要，并将创建时间设为 `EPOCH`。[POM](pom.xml) · [插件配置](https://github.com/GoogleContainerTools/jib/tree/v3.5.2-maven/jib-maven-plugin#configuration)
2. 运行 `clean compile jib:buildTar`。Jib 读取编译后的类和 Maven 依赖，输出 `target/jib-image.tar` 和 `target/jib-image.digest`。本例把 Gson 放在依赖层，把订单应用放在类层。[订单示例](src/main/java/io/github/middlewarelab/jib/OrderStatus.java) · [归档构建命令](https://github.com/GoogleContainerTools/jib/tree/v3.5.2-maven/jib-maven-plugin#build-an-image-tarball)
3. 比对 OCI `index.json` 中的 manifest 摘要，然后读 manifest 的各层摘要。只改业务源码时，依赖层保留原摘要，类层和最终镜像摘要变化。[验证脚本](verify.py)

## 怎么运行和验证

准备 JDK 17、Python 3.9 或更高版本，从仓库根目录运行。首次构建需要访问 Maven 仓库和 `gcr.io`。脚本为本次运行创建临时目录与独立的 Jib 缓存，后两次构建复用缓存，结束后清理归档和临时文件。

```sh
python3 labs/jib-java-layered-tar/verify.py
```

| 实际构建 | 预期结果 |
| --- | --- |
| 初次构建，再用相同输入重建 | 两份 OCI 镜像摘要完全一致。 |
| 只把订单状态从 `ready` 改为 `shipped`，再构建 | 镜像和类层摘要改变，依赖层及其他层摘要一致。 |
| 执行归档中的应用 | 宿主机 Java 从实际类层和依赖层运行，三次分别读到 `ready`、`ready`、`shipped`。 |

验证范围为本地 OCI 构建、归档中的 manifest 与应用层，以及由宿主 Java 执行的应用入口。

2026-12-01 在 macOS 26.5 ARM64、OpenJDK 17.0.16 上实测。相同输入的镜像摘要均以 `15681e353294` 开头，修改订单状态后变为 `4ff74e66954c`。依赖层摘要保持 `bc18212b03d9` 开头。

## 官方资料

- [Jib Maven 3.5.2 发行记录](https://github.com/GoogleContainerTools/jib/releases/tag/v3.5.2-maven)
- [Distroless Java 镜像](https://github.com/GoogleContainerTools/distroless#what-images-are-available)
