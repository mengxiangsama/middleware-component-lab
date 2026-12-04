# AtomicLong 原子取走单机发货增量

## 这个组件在项目中解决什么问题

四个发货线程不断加计数，后台批次负责取走这段时间的增量。若后台分两次操作，先读计数再归零，恰好在中间到来的发货量会被覆盖。 `AtomicLong.getAndSet(0)` 把读取和清零合成一个原子边界，让并发增量落在前一批或下一批，不在这一步消失。

## 怎么使用

1. 准备 JDK 21，无第三方依赖。每个已经配置好的固定仓区或操作维护一个共享 `AtomicLong`。业务确认后调用 `incrementAndGet()` 或 `addAndGet(delta)`。
2. 用单个批次采集者定期调用 `getAndSet(0)`，把得到的量作为区间增量。若采用高并发的 `LongAdder`，它的 `sumThenReset()` 不保证在并发更新下给出同样的原子快照语义。别把周期归零的增量直接暴露成 Prometheus 累计 Counter。
3. 如果批次结果涉及真实结算，仍需有持久化业务记录或可靠增量交付；原子计数并不解决采集后崩溃、重复上报、多个 JVM 汇总或跨时间边界对账。

```sh
java labs/jdk-atomic-warehouse-counts/DrainWarehouseCounter.java
```

## 怎么核对结果

Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。 [验证](DrainWarehouseCounter.java) 用锁存器复现中间插入更新的顺序，再运行四线程真实计数。

| 场景 | 实测 |
| --- | --- |
| 先读出 5，另一个线程加 2，随后清零 | 两批只剩 5；丢 2 |
| 增量在原子取走前／后 | 两批为 7+0 或 5+2，都等于 7 |
| 四个生产者各加 25,000，独立采集者周期取走 | 批次加总 100,000，未取余额为 0 |

这里只测单个内存计数和并发边界，不是上报链路或吞吐基准。

- [AtomicLong API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/atomic/AtomicLong.html#getAndSet(long)) · [LongAdder API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/atomic/LongAdder.html#sumThenReset()) · [OpenJDK 原子类测试](https://github.com/openjdk/jdk/blob/jdk-21-ga/test/jdk/java/util/concurrent/tck/AtomicLongTest.java)
