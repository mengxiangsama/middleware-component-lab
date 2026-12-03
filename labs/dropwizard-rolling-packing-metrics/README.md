# Dropwizard Metrics 查看最近打包批次的包裹量分布

## 项目中解决什么问题

仓库每关闭一个打包批次，就能拿到该批次的包裹数。运营想看刚过去几秒的批次规模是否变小，也想知道进程启动以来已经记录了多少批次。Dropwizard Metrics 的 Histogram 可以用一个滑动时间窗口保留近期样本，另外记录累计观测次数。

## 怎么一起用

1. 引入 `io.dropwizard.metrics5:metrics-core:5.0.8`。在应用启动时向 `MetricRegistry` 注册一次 `packing.packages-per-batch` 直方图，使用 `SlidingTimeWindowArrayReservoir(5, SECONDS, clock)` 保留最近 5 秒的样本。应用可传入 `Clock.defaultClock()`，本例由测试控制时钟。
2. 在每个批次关闭时调用 `recordPackedBatch(packageCount)`。每次调用记录一个观测值，值表示该批次的包裹数。
3. 从 `Histogram.getSnapshot()` 读取窗口内的样本数和中位数，从 `Histogram.getCount()` 读取累计记录的批次。窗口没有样本时可用 `snapshot.size()` 判定。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/dropwizard-rolling-packing-metrics/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16 实测。测试推进逻辑时钟，实际调用 Dropwizard 的采样器和统计 API。

| 逻辑时刻 | 窗口内每批包裹数 | 窗口中位数 | 累计批次 |
| --- | --- | ---: | ---: |
| 3 秒 | `[10, 20, 60, 90]` | 40 | 4 |
| 6 秒 | `[10, 20]` | 15 | 4 |
| 9 秒，记录新批次前 | 空 | — | 4 |
| 9 秒，记录新批次后 | `[30]` | 30 | 5 |

参阅 [Dropwizard Metrics 5.0.8 发布说明](https://github.com/dropwizard/metrics/releases/tag/v5.0.8)、[Metrics Core 直方图](https://www.dropwizard.io/projects/metrics/en/release-5.0.x/manual/core/) 和 [滑动时间窗口采样器源码](https://github.com/dropwizard/metrics/blob/v5.0.8/metrics-core/src/main/java/io/dropwizard/metrics5/SlidingTimeWindowArrayReservoir.java)。
