# RocksDB + Java 一起保存发货累计量和消费位点

一个发货看板按顺序消费同一分区的发货事件，在本机保存东仓的累计发货件数。如果先提交累计量，再单独提交位点，进程可能在两步之间退出。重新读取上次的位点会重放已累计的事件。RocksDB 的 `WriteBatch` 能把这两个键的变更作为一次原子写入。[RocksDB 原子写入](https://github.com/facebook/rocksdb/wiki/Basic-Operations#atomic-updates)

| 组件 | 分工 |
| --- | --- |
| 事件消费循环 | 按分区和位点串行读取。打开存储时读出已完成位点，跳过已经保存的事件。 |
| RocksJava | 使用 `rocksdbjni` 在进程内打开 RocksDB，读取看板累计量和分区位点。 |
| `WriteBatch` | 在一次写入中保存新的累计量和本次事件位点。 |

## 怎么接入

1. 引入 [`org.rocksdb:rocksdbjni:11.12.0`](https://central.sonatype.com/artifact/org.rocksdb/rocksdbjni/11.12.0)，启动时调用 `RocksDB.loadLibrary()`，为消费者打开本机数据目录。本例把初始累计量 `2` 和已完成位点 `40` 一起写入。业务键与分区位点键分别编码。[Maven 配置](pom.xml)
2. 每次处理一个分区的下一条事件，先读已完成位点。重放位点小于或等于已完成位点时跳过。新事件的累计量和位点写入同一批次。本例保留 WAL，调用 `setSync(true)` 等待同步写入后返回。[RocksDB 同步写入](https://github.com/facebook/rocksdb/wiki/Basic-Operations#synchronous-writes)

   ```java
   try (var batch = new WriteBatch();
        var writes = new WriteOptions().setSync(true)) {
       batch.put(countKey, encodedCount);
       batch.put(offsetKey, encodedOffset);
       database.write(writes, batch);
   }
   ```

3. 重启时重新打开目录，按存下的位点恢复读取。本例使用单分区、单写线程。多个写线程更新同一个累计键时，还要为读、算、写整个过程做串行化或事务控制。位点和状态的原子性只覆盖同一个 RocksDB 实例中的批次，向外部数据库写入或确认 Broker 需要各自的接入方案。

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络，从仓库根目录运行。测试用 JUnit 临时目录管理两份实际 RocksDB 数据库，关闭并重新打开各自目录后检查状态。

```sh
./mvnw -B -ntp -f labs/rocksdb-shipment-checkpoint/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 RocksDB JNI 11.12.0 上实测，两项测试通过。位点 `41` 的事件增加 3 件，位点 `42` 增加 2 件。[测试代码](src/test/java/io/github/middlewarelab/rocksdb/ShipmentCheckpointTest.java)

| 写入方式 | 重新打开库后 | 重放位点 41 后 | 再处理位点 42 |
| --- | --- | --- | --- |
| 一批提交累计量和位点 | 5 件、位点 41 | 5 件、位点 41 | 7 件、位点 42 |
| 先单独写累计量，随后在写位点前退出 | 5 件、位点 40 | 8 件、位点 41 | 无需执行 |

第二项测试通过关闭并重开数据库模拟两次写入之间退出，验证的是处理进度的状态边界。
