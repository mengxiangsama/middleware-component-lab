# JDK 集合快照：运营还没发布，旧类目预览不能跟着草稿改

**解决什么问题？** 一款评级卡的目录版本 1 要填「系列、评级」，运营把草稿改成「系列、语言」但还没发布。Java 若只对外层映射调用 `Map.copyOf`，映射值仍指向原来可变的列表。用同一个版本 1 预览，缺项会偷偷从「评级」变成「语言」。

**怎么使用？** 在类目配置装载边界，把每个类目的必填字段列表复制成不可修改的列表，再复制外层映射。规范中的字段名是不可变字符串；元素若改成可变对象，应先转成不可变值，不能只再包一层。整版验完后用 `AtomicReference` 一次替换，请求开始时取得一次快照，后续计算和版本号用同一对象。

1. **依赖：** JDK 21，无其它依赖。编辑器的草稿由单一装载步骤持有，复制期间不允许其它线程改它；若来源并发可变，先固定输入版本，不能靠 `copyOf` 防止复制时混版。
2. **发布入口：** 按 [示例](Verify.java) 先冻结再验各类目字段；坏字段或旧版本不能替换现行对象。在真实应用用可信目录版本，而不是客户端随便传的数字。
3. **预览端：** 记下快照版本、类目与必要的缺项；草稿变更不影响已在计算的预览。真正发布版本 2 才使后续请求看到新要求；运营确认应到 MySQL 用[原预览与当前版本门禁](../../docs/scenarios/catalog-category-approval.md)，不能拿内存旧对象直接落库。

```bash
java labs/jdk-category-preview-snapshot/Verify.java
java -ea labs/jdk-category-preview-snapshot/Verify.java
```

2026-12-20，在 Linux x86_64 / OpenJDK 21.0.13.1 验证：浅复制使未发布的「语言」出现在版本 1；逐层冻结后旧请求一直缺「评级」，坏候选不切换，合法版本 2 才缺「语言」。发布之后再次改草稿，读到的版本 2 不变；从返回的结构直接修改内、外层均被拒绝。单 JVM 合成演示，未运行 MySQL、Nacos 或实际商品审批；未测并发加载或跨实例传播。

依据：[JDK 21 Map 的不可修改映射](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Map.html#unmodifiable) · [OpenJDK 21 Map 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/Map.java)。
