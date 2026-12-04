# JDK Flight Recorder 记录发货导出的业务阶段

## 这个组件在项目中解决什么问题

仓库导出失败时，一个总耗时无法说明是读入数据失败，还是结果文件发布失败。用 JDK Flight Recorder（JFR）记录每个阶段的耗时、结果和行数，并用同一个诊断 ID 串起同次导出。预期是：成功时能看到读入及发布两条事件，坏输入只有读入失败，写不出文件时能看到读入成功而发布失败。

JFR 负责录制，Java NIO 负责文件读取和同目录原子发布，`RecordingFile` 负责解析录制结果。录制不决定业务是否成功，仍要核对最终文件及失败后的目录状态。

## 怎么使用

1. 使用含 `jdk.jfr` 和 `jdk.compiler` 模块的 JDK 21，不需要 Maven 依赖。在 [示例代码](ShipmentExportRecording.java) 中定义一个继承 `Event` 的事件类，字段只放脱敏诊断 ID、阶段、结果和行数，不放原始订单、收件信息、CSV 内容或异常堆栈。
2. 在导出服务的读取校验与文件发布边界分别调用 `begin()`，在 `finally` 中 `end()` 和 `commit()`。异常依旧递交给调用方。写出时先写同目录临时文件，再执行原子移动；这个实验不在文件系统不支持原子移动时悄悄回退成普通写入。
3. 启动短时 `Recording`，启用 `lab.ShipmentExportPhase` 并设置零阈值，以便记录本例很快失败的阶段。用 `RecordingFile` 按诊断 ID 和阶段核对；有 JDK 命令行工具时也可运行 `jfr print --events lab.ShipmentExportPhase <录制文件>`。在应用中接入时应限制录制范围、时长和文件访问；JFR 不是交易审计或持久任务状态。

从仓库根目录运行（退出时只删除本次的临时目录）：

```sh
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r -- "$work_dir"' EXIT
    java labs/jfr-shipment-export-phases/ShipmentExportRecording.java "$work_dir"
)
```

## 怎么核对结果

| 测试输入 | 文件结果 | 启用时的 JFR 事件 |
| --- | --- | --- |
| 两笔有效运单，共 200 分 | 发布完整的两行 CSV | `load=OK:2`、`publish=OK:2` |
| 错误的 CSV 表头 | 没有输出文件 | 只有 `load=FAILED:0` |
| 发布目标是已有内容的目录 | 原内容不变，没有残留临时文件 | `load=OK:2`、`publish=FAILED:0` |
| 禁用自定义事件后重复三项 | 同样的业务结果 | 0 条自定义事件 |

在 Debian 13 x86_64、OpenJDK 21.0.13.1 上实测。每次启用录制均核对 5 条事件，禁用时为 0 条；验证真实录制文件、文件完整性及清理。不含生产吞吐、跨 JVM 关联或并发文件发布。这里的输入是固定格式示例，不是通用 CSV 解析器。

- [JDK Event API 与自定义示例](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/Event.html) · [Recording API](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/Recording.html)
- [OpenJDK JFR API 实测用例](https://github.com/openjdk/jdk/tree/jdk-21-ga/test/jdk/jdk/jfr/api) · [RecordingFile](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/consumer/RecordingFile.html)
