# JDK Flight Recorder 定位发货确认线程等待的锁

发货确认偶发变慢时，可能是导入线程还在持有共享对象的 `synchronized` 锁。JDK Flight Recorder 的 `jdk.JavaMonitorEnter` 事件记录进入 monitor 的等待时长、被阻塞线程、前一个持有者和进入处的调用栈，可以把延迟定位到具体 Java 方法。[OpenJDK 事件定义](https://github.com/openjdk/jdk/blob/master/src/hotspot/share/jfr/metadata/metadata.xml)

| 组件 | 分工 |
| --- | --- |
| JVM 与 JFR | 记录满足阈值的 monitor 竞争事件和调用栈。 |
| `RecordingFile` | 在 Java 中读取录制文件，筛选目标锁并核对字段。 |
| JDK 的 `jfr print` | 在命令行查看录制结果，交叉核对线程与调用位置。 |

## 怎么接入

1. 在复现环境短时录制，启用 `jdk.JavaMonitorEnter`、设置等待阈值并保留调用栈。本例用 [Java Recording API](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/Recording.html) 设置 20 毫秒，并只启用要观察的事件。
2. 让导入线程先持有 `ShipmentDesk` 的锁，再让另一个线程进入 `confirmShipment()`。测试等到确认线程处于 `BLOCKED`，为本地复现留出约 125 毫秒后释放锁。
3. 用 `RecordingFile` 或 `jfr print` 查看结果。按 `monitorClass` 找到业务对象，先看 `eventThread` 和当前调用栈，再看 `previousOwner` 是哪个线程。该事件的调用栈记录等待线程进入锁的位置。[RecordingFile](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/consumer/RecordingFile.html) · [jfr 命令](https://docs.oracle.com/en/java/javase/21/docs/specs/man/jfr.html)

## 怎么运行和验证

准备 JDK 21。从仓库根目录运行，录制文件放在临时目录，退出时清理。

```sh
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r -- "$work_dir"' EXIT
    java labs/jfr-shipment-lock/ShipmentLockRecording.java "$work_dir/shipments.jfr"
    jfr print --events jdk.JavaMonitorEnter "$work_dir/shipments.jfr"
)
```

2026-12-03 在 macOS ARM64 和 Corretto 21.0.5 上实测两次，JFR 文件内各记录一条目标锁竞争。

| 字段 | 实测值 |
| --- | --- |
| `monitorClass` | `ShipmentLockRecording$ShipmentDesk` |
| `eventThread` | `shipment-confirm` |
| `previousOwner` | `shipment-import` |
| 栈顶方法 | `ShipmentDesk.confirmShipment()` |
| 等锁时长 | 约 127–128 毫秒 |

将录制阈值提高到 2 秒后，该事件未写入文件，验证脚本按预期报出缺少目标事件。JFR 的阈值影响能看到的竞争，测试时间仅对应这个人工制造的场景。[示例代码](ShipmentLockRecording.java)
