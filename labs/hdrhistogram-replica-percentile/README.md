# HdrHistogram：跨实例延迟 P95 要合并分布，不要平均 P95

## 解决什么问题，怎么使用

报价服务一个实例处理 1000 笔 10 ms 的请求，另一个只处理 10 笔 500 ms。平均两个实例的 P95 得 255 ms，既不代表整站请求，也掩盖少量慢请求的分布。把同一时间窗、同一单位的直方图合并，再求全量百分位。

准备 JDK 21、curl 和 Maven Central 网络。在仓库根目录运行：

```sh
sh labs/hdrhistogram-replica-percentile/verify.sh
```

脚本临时下载 HdrHistogram 2.2.1；真实执行计数、压缩编码、解码、合并和百分位，退出清理 JAR。

## 在哪里接入

1. 每个实例按同一个观测窗口记录真实请求耗时，约定单位和分辨精度。测试用毫秒以及 3 位有效数字。实际估算带宽与精度前，应确定最高追踪值；监控同一 URL 或业务范围时不要混用不同指标。
2. 上报直方图而不是仅上报 P95 数字。可使用 `encodeIntoCompressedByteBuffer` 传输，聚合端用指定格式解码，并用同单位直方图的 `add` 合并；要避免同一实例、同一窗口重复加入。
3. 从合并的样本数、P95、P99.9 和慢请求计数一起判断。按请求的总体分布不是按实例公平平均；没有数据或缺实例时单独呈现采集覆盖，不把未报数据当作零延迟。

## 如何核对

| 指标 | 实际结果 |
| --- | --- |
| 两实例单独 P95 的平均值（错误对照） | 255 ms |
| 1010 条合并分布的 P95 | 10 ms |
| 合并后的 P99.9 和 500 ms 请求数 | 500 ms、10 条 |

这里只有合成耗时和 Java 编码缓冲，未跑真实流量、指标收集网络、Prometheus 或负载压测，不校正在压测中漏掉的采样。

[HdrHistogram 官方仓库](https://github.com/HdrHistogram/HdrHistogram) · [官方 2.2.1 Release](https://github.com/HdrHistogram/HdrHistogram/releases/tag/HdrHistogram-2.2.1) · [AbstractHistogram API](https://www.javadoc.io/doc/org.hdrhistogram/HdrHistogram/2.2.1/org/HdrHistogram/AbstractHistogram.html)
