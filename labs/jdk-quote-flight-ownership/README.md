# Java ConcurrentHashMap：合并运费询价时，旧回包不能删除新请求

## 这个组件在项目中解决什么问题

同一个购物篮的相同询价可以共用一次在途查询。第 1 次到达**上游截止**，服务移走已结束等待的旧项；第 2 次重新发出。第 1 次的迟到回包若只按业务键删除记录，会把第 2 次还在等待的登记删掉。第三个等待者本应加入第 2 次，却又触发承运商调用。

## 怎么使用

1. JDK 21，无外部依赖。在单进程询价入口用 `putIfAbsent` 登记独立的共享 Future，仅登记成功者发起实际请求。业务键须包含所有决定价格、授权的维度，例如租户、仓库、承运商账户、购物篮版本、地址版本和报价条件，不能只按 SKU；共享 Future 留在内部，调用方拿副本。
2. 每次回包、失败或上游截止，都携带自己登记时的 Future。用 `remove(key, owner)` **原子**比较后删除，只有胜出的一侧完成自己的结果；不要用先 `get` 再 `remove(key)`。本例用原生 `CompletableFuture` 作为唯一对象，切勿复用会让不同尝试比较相等的值。移出和回传是两步，这不是结果缓存，后续请求可能马上发新一轮。
3. 调用方自己的等待截止只结束自己的副本，不能使用上游退休路径。上游本身仍需要有界请求、取消和重试；退出在途表不代表撤回了 HTTP 或计费。有副作用的写操作不能套用此读侧重发。若另存报价，还需按实际来源版本校验发布，不能让迟到回包改缓存。

```java
if (active.remove(key, owner)) {
    owner.complete(quote);
}
```

```sh
java labs/jdk-quote-flight-ownership/Verify.java
```

**2026-12-20 实测**：OpenAI 云端 Debian 13 x86_64 / OpenJDK 21.0.13.1；连续三次。通过实际 Java 执行器把第 1 次回包安排在第 2 次登记之后。按键删除使后来的等待者发第 3 次；掌握登记对象的条件删除留下第 2 次，新旧等待者的结果没有串单。两名仍在等待的调用方都收到 1200 分／修订 2，原调用仍超时，迟到的旧定时通知也不能移走新任务。

调度与报价使用合成夹具，发起次数是进入业务发送分支的次数，不是实际 HTTP 或账单。未验证 HTTP 取消、同时到达压力、跨进程复用、实际承运商或缓存版本发布。

参考：[Java ConcurrentHashMap](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ConcurrentHashMap.html#remove(java.lang.Object,java.lang.Object)) · [Java CompletableFuture](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) · [OpenJDK ConcurrentHashMap 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/ConcurrentHashMap.java)。
