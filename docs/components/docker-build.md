# Dockerfile 构建与本地验证

[目标仓库架构核对](../scenarios/registry-image-platform.md)在部署前确认远端平台、子摘要与 config。遇到[嵌套索引或平台字段缺失](../scenarios/registry-image-platform.md#unresolved-platform)，用[逐层核对](../scenarios/registry-image-platform.md#tree-audit)区分重复路径、多份候选和已清理分支。[Distribution 回环实测](../../labs/oci-registry-platform-gate/README.md#tree-audit)可在 Apple 芯片 Mac 上复现。

发布标签可能指到报告时，先[核实将要部署的 manifest](../scenarios/registry-image-platform.md#artifact-review)。[回环对照](../../labs/oci-registry-platform-gate/README.md#artifact-review)中，报告和镜像使用同一个 amd64 config，改回正确标签后仍可按原摘要区分两者。

索引多出 `unknown/unknown` 时，查[BuildKit 格式的证明与平台镜像配对](../scenarios/registry-image-platform.md#buildkit-pairs)。回环示例核对声明指向的镜像摘要，未验证构建来源。

若清单可读、拉取层却报 404，按[发布时的根摘要回读镜像层](../scenarios/registry-image-platform.md#selected-layers)。重新压缩可能保留 DiffID 却改变仓库中的文件摘要。 [zstd 小层实测](../scenarios/registry-image-platform.md#selected-zstd-layers)进一步区分仓库字节摘要与解压 DiffID。

若元数据已匹配、但入口仍报启动错误，见 [Registry 通过后的脚本与 helper 核对](../scenarios/registry-image-platform.md#entrypoint-linux-exec)。Linux 主机的直接执行对照不能替代目标容器的冒烟测试。

[Java CI 还没启动 Maven](../scenarios/java-ci-maven-bootstrap.md)：[Wrapper 冷启动实测](../../labs/maven-wrapper-bootstrap/README.md)区分发行包下载、校验、现成解包缓存与 POM 失败；固定官方包摘要，不清共享依赖缓存；[CI 只重试发行包下载](../scenarios/java-ci-maven-bootstrap.md#ci-download-retry)，项目 Verify 单独运行；[标准 Central 连续 429 的归档回退](../scenarios/java-ci-maven-bootstrap.md#central-429-archive)仍使用同版本和同一固定摘要。若运行节点有批准的原版 ZIP，见[预置包与离线导入测试](../scenarios/java-ci-maven-bootstrap.md#approved-zip)，另查插件、依赖和本次测试报告。

## Docker BuildKit

从仓库根目录构建 RocketMQ 事务实验。现有 Dockerfile 使用 Java 17 运行时，从 Maven 的 `target/` 复制可执行 JAR，最后以 exec 形式启动 Java。传给构建命令的 `.` 是构建上下文，`.dockerignore` 只把所需的 JAR 从 `target/` 纳入上下文。

```bash
./mvnw --batch-mode clean package
docker build -t rocketmq-transaction-lab:local .
docker image inspect rocketmq-transaction-lab:local --format '{{.Id}} {{.Os}}/{{.Architecture}}'
```

常用选项包括 `-f path/to/Dockerfile` 指定 Dockerfile、`-t` 指定镜像名和标签、`--platform` 指定目标平台。Buildx 使用独立 builder 时，单平台构建可加 `--load` 把结果载入本机镜像库。需要多平台镜像时，使用同时支持目标平台的基础镜像并选择能保存多平台结果的输出。 [Dockerfile 指令](https://docs.docker.com/reference/dockerfile/) · [构建上下文](https://docs.docker.com/build/concepts/context/) · [Buildx 选项](https://docs.docker.com/reference/cli/docker/buildx/build/)

**多阶段用法**。在第一个 `FROM` stage 内装入 JDK 和构建工具，执行 Maven 打包。第二个 stage 只放 JRE 与 `COPY --from=build` 得到的制品。构建失败时可以通过 `--target build` 检查构建阶段。用构建密钥时，使用 BuildKit secret mount 供特定的 `RUN` 指令读取，避免把凭证放进 `ARG`、`ENV` 或镜像层。 [多阶段构建](https://docs.docker.com/build/building/multi-stage/) · [Build secrets](https://docs.docker.com/build/building/secrets/)

**镜像验证**。下面两条命令检查镜像里的 Java 版本和 JAR 是否存在。应用启动还需要可达的 NameServer、Broker 广播地址和已创建的事务 Topic。容器内的 `127.0.0.1` 属于该容器，应用从宿主机启动时可按仓库实验连接 Compose。 [运行事务消息实验](../../README.md#run-locally)

```bash
docker run --rm --entrypoint java rocketmq-transaction-lab:local -version
docker run --rm --entrypoint sh rocketmq-transaction-lab:local -c 'test -s /app/app.jar'
```

## Jib Maven

Java 服务可以用 Jib 的 `jib:buildTar` 从 Maven 直接生成本地 OCI 镜像归档。它把应用类和依赖放到不同的层，便于构建时复用未变化的内容。运行 [Jib Maven + OCI 镜像层实验](../../labs/jib-java-layered-tar/README.md)，核对重建摘要与 Java 代码改动影响的层。[Jib Maven 构建归档](https://github.com/GoogleContainerTools/jib/tree/v3.5.2-maven/jib-maven-plugin#build-an-image-tarball)

## Docker Compose

- **常用功能**。用同一份 YAML 启动多个容器，声明环境变量、端口、网络、卷、健康检查与启动条件。先用 `docker compose config --quiet` 校验配置，再用 `docker compose up -d` 启动，通过 `docker compose ps -a` 与 `docker compose logs` 核对长运行服务和一次性初始化任务。 [Compose CLI](https://docs.docker.com/reference/cli/docker/compose/) · [启动顺序](https://docs.docker.com/compose/how-tos/startup-order/)
- **本仓库用法**。现有 `compose.yaml` 启动 RocketMQ NameServer、Broker 和 Topic 初始化任务。依赖项通过健康检查或成功退出后再启动。应用可按 README 从宿主机启动，检查 NameServer 和 Broker 广播地址。 [实验步骤](../../README.md#run-locally)
- **验证**。检查容器端口是否被占用、依赖是否 healthy、一次性初始化容器的退出码及应用连接日志。Compose 健康检查反映容器当前状态，Kubernetes 的就绪与存活探针分别由集群处理。 [Kubernetes Probes](release-tools.md#kubernetes-probes)
