# RxJava Flowable 保留导出任务的最新进度

## 项目中解决什么问题

仓库导出任务连续上报进度，一些页面来不及逐条刷新。进度百分比是当前状态的快照，页面再次请求更新时，可以直接显示手上最新的进度。RxJava 的 `onBackpressureLatest()` 会为每个下游订阅保留最新的待交付值，减少过时进度在慢页面上排队。

## 怎么一起用

1. Maven 引入 `io.reactivex.rxjava3:rxjava:3.1.12`，把一个导出任务的进度作为 `Flowable<Progress>` 发布。示例用 `PublishProcessor` 发送 `EXPORT-42` 的百分比。 [Maven POM](pom.xml)
2. 为界面的进度流调用 `onBackpressureLatest()`。下游有需求时直接交付进度，需求耗尽时新进度替换前一个待交付值。页面适配层每次准备好刷新时调用 `request(1)`。操作符本身沿用调用线程，界面调度由适配层负责。 [Flowable onBackpressureLatest API](https://github.com/ReactiveX/RxJava/blob/v3.1.12/src/main/java/io/reactivex/rxjava3/core/Flowable.java#L12820-L12856)
3. 页面关闭时取消自己的订阅。将此策略放在允许跳过中间百分比的展示流上，并为每个导出任务单独发布进度。多线程发布时，用 `toSerialized()` 序列化对 `PublishProcessor` 的调用。 [实验代码](src/test/java/io/github/middlewarelab/rxprogress/ExportProgressTest.java)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/rxjava-latest-export-progress/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、RxJava 3.1.12 实测两项通过。测试用 `TestSubscriber` 精确控制请求数量，并核对实际收到的值和终止信号。

| 订阅行为 | 实测结果 |
| --- | --- |
| 快订阅者始终有需求 | 依次收到 0%、10%、30%、70%、100%，随后完成 |
| 慢订阅者先请求 1 条，在 70% 和上游完成时各补 1 条 | 依次收到 0%、70%、100%，取得最后待交付的 100% 后才收到完成信号 |
| 无需求时取消订阅 | 上游移除该订阅，再请求 1 条也不会收到待交付进度 |

在对照测试中，慢订阅者直接订阅 `PublishProcessor` 时，需求用完后的新进度触发 `MissingBackpressureException`。

实验用 JUnit 验证 Java 进程内的订阅需求、完成和取消。HTTP SSE 的断线补发见 [Spring WebFlux 导出进度](../webflux-export-progress-sse/README.md)。

[RxJava 3.1.12 发布说明](https://github.com/ReactiveX/RxJava/releases/tag/v3.1.12) · [官方操作符测试](https://github.com/ReactiveX/RxJava/blob/v3.1.12/src/test/java/io/reactivex/rxjava3/internal/operators/flowable/FlowableOnBackpressureLatestTest.java)
