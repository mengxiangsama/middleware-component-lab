# 分布式日志组件

本页收录日志采集、解析转发与集中查询组件的常用入口。示例用测试日志，部署和插件配置以对应版本的文档为准。

## Python ContextVar 和阻塞线程

同步承运商 SDK 放进线程时，使用 `asyncio.to_thread` 将调用任务的追踪上下文带进线程。[实测：两笔运单的 SDK 追踪隔离](../../labs/python-carrier-thread-trace/README.md)。

## Node.js AsyncLocalStorage

Node.js HTTP 入口为各请求建立异步作用域，日志读取其中的内部请求号。运行 [承运商回调上下文测试](../../labs/node-async-context-carrier/README.md)，核对两个回调交错完成时的成功、失败和错标对照。

## Zap

Go 报价服务面对反复超时时，可给 JSON 输出 Core 加上 `NewSamplerWithOptions`，稳定的消息文本和级别决定采样组，仓库和请求号作为结构化字段保留。运行 [Zap 承运商日志采样](../../labs/zap-carrier-log-sampling/README.md)，核对窗口内放行次数、不同级别和新一秒窗口。[Zap 采样 API](https://pkg.go.dev/go.uber.org/zap/zapcore#NewSamplerWithOptions)

## Logback

发货应用需要把普通运行日志交给后台线程时，可用 `AsyncAppender` 包装写文件或采集端的 appender。低于剩余容量阈值时可丢弃低级别日志，队列填满后是否阻塞调用线程由 `neverBlock` 决定。运行 [Logback 异步日志过载](../../labs/logback-async-overload/README.md)，在可控的慢下游验证 INFO 丢弃、WARN 入队及下游恢复后的顺序。[Logback AsyncAppender](https://logback.qos.ch/manual/appenders-async-sift.html#AsyncAppender)

[发货异步日志状态快照](../scenarios/shipment-async-log-state.md)：同一条正文与结构化状态可能因可变对象而不一致。在业务线程取不可变字段，保留正常异步输出。隔天重跑或迟到冲突见[DuckDB 跨批核对](../scenarios/shipment-async-log-state.md#history)。重投后计数翻倍或状态冲突，见[按事件核对](../scenarios/shipment-async-log-state.md#replay)。轮转后少行先查[归档和当前文件](../scenarios/shipment-async-log-state.md#window)。若索引结果仍错，先比对[JSON 文件的正文、参数和状态](../scenarios/shipment-async-log-state.md#json-file)。

## Python 日志队列

[有界日志队列过载](../../labs/python-logging-bounded-shipment-queue/README.md)实测满队列下的默认丢弃、独立计数与业务结果。

多个 Worker 只往队列送日志，由一个监听端写入并轮转，避免每个进程各自移动文件。[发货日志轮转](../../labs/python-logging-worker-rotation/README.md)回查两个进程的请求号和各自顺序。

## logrotate

系统负责外部归档时，应用需要在改名后重新打开当前文件。运行 [logrotate + Python 发货日志](../../labs/logrotate-shipment-file-reopen/README.md)，对照普通描述符、感知重开以及复制后截断。和上节应用自己轮转不同，不要让两套机制轮转同一文件。

## SLF4J MDC 嵌套恢复

[同线程发货日志](../../labs/logback-shipment-mdc-nested-scope/README.md)实测 putCloseable 关闭只删键，以及显式恢复后不会误删外层编号。

## Micrometer Context Propagation

异步任务的日志可以用 MDC 带发货请求号。通过 `Slf4jThreadLocalAccessor` 选定字段，再用 `ContextExecutorService` 在提交时捕获字段并在执行时临时恢复。运行 [Micrometer + Logback 线程池日志](../../labs/micrometer-mdc-executor/README.md)，核对两个请求号、失败日志和后续任务的真实 MDC。[Micrometer 上下文传播](https://docs.micrometer.io/context-propagation/reference/purpose.html)

## Fluent Bit

Fluent Bit 负责从应用文件或容器采集日志，再解析、过滤和转发。Java 堆栈需要保留为完整事件时，可以在采集阶段完成多行合并，再交给日志存储。

- **采集与解析**｜用 Tail 追踪文件，用单独的 `db` 保存读取偏移。JSON Lines 可用 JSON parser。Docker 或 CRI 拆分的日志用 `multiline.parser: docker, cri` 复原片段。对应用堆栈则选择与实际日志匹配的多行规则，先用连续两条异常测试分组。核对轮转策略与长行设置，`skip_long_lines` 会丢弃超长行并继续读取。 [Tail 输入](https://docs.fluentbit.io/manual/data-pipeline/inputs/tail) · [多行解析](https://docs.fluentbit.io/manual/data-pipeline/parsers/multiline-parsing)
- **过滤与输出**｜输入的 Tag 用于匹配 Filter 和 Output。结构化日志可用 Modify 移除顶层敏感字段。密钥、Cookie 或手机号也可能出现在原始 `message`、嵌套对象和未解析日志中，要在源端拦截或按实际结构过滤。确认输出后可换用 Loki 等目标插件。 [Modify Filter](https://docs.fluentbit.io/manual/data-pipeline/filters/modify) · [Loki Output](https://docs.fluentbit.io/manual/data-pipeline/outputs/loki)
- **断线与丢弃**｜用 `storage.path` 和输入 `storage.type: filesystem` 配置文件缓冲。各输出可用 `storage.total_limit_size` 限制积压，达到该上限时会丢弃该输出队列中最旧的 chunk。记录输出的 `Retry_Limit`，核对重试用尽及不可重试错误如何处理。Tail 的 `db` 仅记录读取位置，缓冲与下游接收情况需另外验证。 [缓冲](https://docs.fluentbit.io/manual/data-pipeline/buffering) · [重试](https://docs.fluentbit.io/manual/administration/scheduling-and-retries)
- **最小用法**｜保存下方配置为 `fluent-bit.yaml`，在测试文件写入 `{"message":"order created","access_token":"sample-only"}` 一行，使用 `fluent-bit -c fluent-bit.yaml` 查看 stdout。检查保留 `message` 且移除 `access_token`。再对实际输出分别验证下游断线恢复、进程重启与文件轮转，并统计缺失、重复和跳过的记录。 [YAML 配置](https://docs.fluentbit.io/manual/administration/configuring-fluent-bit/yaml)

```yaml
parsers:
  - name: lab_json
    format: json
pipeline:
  inputs:
    - name: tail
      path: /tmp/middleware-lab.log
      db: /tmp/middleware-lab-tail.db
      read_from_head: true
      parser: lab_json
      tag: lab.file
  filters:
    - name: modify
      match: lab.file
      Remove: access_token
  outputs:
    - name: stdout
      match: lab.file
```

### 合并 Java 异常堆栈

用 Tail 的 `multiline.parser` 识别异常首行和续行。运行 [Fluent Bit 多行日志实验](../../labs/fluent-bit-java-multiline/README.md)，核对两个相邻 Java 异常分别生成一条 JSON 事件，且普通日志、堆栈帧和嵌套原因完整保留。

### 搭配 Loki 集中检索完整堆栈

排查订单失败时，用 Fluent Bit 读取应用文件、合并堆栈并附上服务与环境标签，再通过 `POST /loki/api/v1/push` 发给 [Loki](#grafana-loki)。Loki 按标签组织日志，排查时用 LogQL 在订单服务范围内按错误正文定位，再查看同一条事件里的异常原因和堆栈。[对接配置与联调步骤](../../labs/fluent-bit-java-multiline/README.md#搭配-loki-集中检索完整堆栈)。

## Logstash

- **常用接入**｜`input → filter → output`。可用 file input 追踪本地日志，或用 Beats、HTTP input 接收事件。JSON 可在输入使用 codec 解码，文本常用 grok 或 dissect 提取字段，随后用 date 解析时间，用 mutate 归一字段和删除敏感数据。stdout 可检查结果，Elasticsearch output 可用于写入索引或数据流。 [处理流程](https://www.elastic.co/docs/reference/logstash/how-logstash-works) · [Elasticsearch Output](https://www.elastic.co/docs/reference/logstash/plugins/plugins-outputs-elasticsearch)
- **多行与敏感字段**｜单源文件可用 multiline codec 合并 Java 堆栈。Beats 等接收多个主机的输入应在发送端先完成合并，以免主机之间的日志片段混入同一事件。使用 `remove_field` 或 `gsub` 时要检查 `message`、`[event][original]` 及解析失败路径。Persistent Queue 位于 filter 之前，输入事件可能以原始内容进入队列。敏感信息应在产生时过滤，并核对队列和死信的内容与访问权限。 [多行 Codec](https://www.elastic.co/docs/reference/logstash/plugins/plugins-codecs-multiline) · [Mutate Filter](https://www.elastic.co/docs/reference/logstash/plugins/plugins-filters-mutate) · [Persistent Queue](https://www.elastic.co/docs/reference/logstash/persistent-queues)
- **积压与死信**｜打开 `queue.type: persisted` 后，恢复时会重送未处理完成的事件。队列达到 `queue.max_bytes` 时对输入施加背压。核对输入是否支持确认、checkpoint 间隔和单机磁盘边界。DLQ 适用于受支持的不可重试错误，例如 Elasticsearch output 的部分文档错误。有明确错误的网络中断通常按输出插件的重试策略处理。检查死信上限、清理及重读入口。 [Persistent Queue](https://www.elastic.co/docs/reference/logstash/persistent-queues) · [Dead Letter Queue](https://www.elastic.co/docs/reference/logstash/dead-letter-queues)
- **最小用法**｜将配置保存为 `lab.conf`，运行 `bin/logstash -t -f lab.conf` 检查配置，随后用 `bin/logstash -f lab.conf` 读入上面的测试 JSON。stdout 应保留 `message` 并移除顶层样例字段。接入实际输出后，制造断线、解析错误和数据映射错误，检查积压、恢复与死信去向。 [命令行](https://www.elastic.co/docs/reference/logstash/running-logstash-command-line) · [Stdin Input](https://www.elastic.co/docs/reference/logstash/plugins/plugins-inputs-stdin)

```text
input { stdin { codec => json } }
filter { mutate { remove_field => ["access_token"] } }
output { stdout { codec => rubydebug } }
```

## Vector

Vector 将日志接进 source，使用 Remap 和 Vector Remap Language 校验、筛选或重建事件，再用 Route 把不同结果发给各自的 sink。发送业务日志前，可按允许字段生成新的记录，并为坏行生成固定原因。[Remap](https://vector.dev/docs/reference/configuration/transforms/remap/) · [Route](https://vector.dev/docs/reference/configuration/transforms/route/)

运行 [Vector + HTTP 日志接收端](../../labs/vector-log-routing/README.md)，核对合格的发货事件只带允许字段，坏记录走诊断输出。

### 失败输出也需要字段白名单

错误或中止重路由的是原始事件。独立投递前重建最小诊断，别直接把 `.dropped` 接到远端。[实测：Vector 失败输出脱敏](../../labs/vector-shipment-dropped-sanitize/README.md)。

## Grafana Alloy

发货服务写文件日志时，可用 Alloy `loki.source.file` 继续读取新行，再由 `loki.write` 转发到 Loki 写入端点。将服务和仓库放进标签，订单号留在正文。运行 [Grafana Alloy + Loki 写入实验](../../labs/grafana-alloy-shipment-logs/README.md)，在测试端解码两次真实请求并核对正文和标签。[Grafana Alloy loki.source.file](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.file/) · [Loki 写入 API](https://grafana.com/docs/loki/latest/reference/loki-http-api/#ingest-logs)

## Grafana Loki

发货日志的新旧格式混写时，运行 [Loki JSON 错误管道](../../labs/loki-shipment-json-errors/README.md)，对照指标拒绝、有效分仓计数和坏行留存。

Loki 负责集中存储和查询日志。已使用 Fluent Bit 采集应用文件时，沿用同一条采集链路即可送入 Loki。示例见 [搭配 Fluent Bit 采集和查询 Java 堆栈](#搭配-loki-集中检索完整堆栈)。

- **写入与存储**｜聚合日志并索引各 Stream 的标签组合，日志内容存入 chunk。由客户端或采集器通过 `POST /loki/api/v1/push` 写入，在 Grafana Explore 选择 Loki 数据源查看，或用 `GET /loki/api/v1/query_range` 查询时间范围。检查租户配置及实际鉴权入口。用 Compactor 配置和验证保留期。 [HTTP API](https://grafana.com/docs/loki/latest/reference/loki-http-api/) · [存储](https://grafana.com/docs/loki/latest/operations/storage/) · [日志保留](https://grafana.com/docs/loki/latest/operations/storage/retention/)
- **标签与敏感字段**｜索引标签优先选服务名、环境等低基数且值域稳定的字段。Trace ID 或订单号可按需保留在正文或受支持的结构化元数据中。凭证与隐私数据在入库前删除或脱敏，同时检查标签、结构化元数据和正文。 [标签基数](https://grafana.com/docs/loki/latest/get-started/labels/cardinality/)
- **最小用法**｜写入一条标签为 `service_name=orders` 和 `environment=lab` 的 JSON 日志，正文示例为 `{"message":"payment callback failed","level":"ERROR"}`。用下方 LogQL 先缩小 Stream 和行范围，再解析 JSON 并筛选级别。调试时验证时间范围、标签、字段名称和 `__error__` 解析错误。 [LogQL 日志查询](https://grafana.com/docs/loki/latest/query/log_queries/)
- **故障验证**｜暂停写入入口，观察客户端缓冲与重试。恢复后按时间戳和测试事件标识核对缺失、重复及迟到日志。检查限流、超出允许的时间范围和非法标签产生的拒绝原因，再对照发送端的重试与丢弃统计。 [排查写入问题](https://grafana.com/docs/loki/latest/operations/troubleshooting/troubleshoot-ingest/)

```logql
{service_name="orders", environment="lab"} |= "payment callback" | json | __error__="" | level="ERROR"
```
