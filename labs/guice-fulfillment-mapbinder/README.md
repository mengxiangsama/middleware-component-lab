# Guice MapBinder + Java 按发货履约方式选择策略

## 项目中解决什么问题

发货服务需要根据履约方式决定下一站。例如，到店自提进入备货台，承运发货进入物流交接。每种方式可以由自己的 Java 模块注册，业务服务通过统一的策略表执行对应逻辑。若两份模块同时声明处理同一种方式，Guice 可以在创建注入器时报告冲突。

## 怎么一起用

1. Maven 引入 `com.google.inject:guice:7.0.0`。Guice 7 支持 Jakarta 注入注解，本例用构造器上的 `jakarta.inject.Inject` 接收 `Map<Mode, HandoffStrategy>`。 [Guice 7 发布说明](https://github.com/google/guice/wiki/Guice700)
2. 到店自提模块与承运发货模块分别用 `MapBinder.newMapBinder(binder(), Mode.class, HandoffStrategy.class)` 添加自己的键和策略。应用启动时将已启用模块传给 `Guice.createInjector(new PickupModule(), new CourierModule())`。 [Guice MapBinder 指南](https://github.com/google/guice/wiki/Multibindings#mapbinder)
3. 用 `injector.getInstance(FulfillmentPlanner.class)` 取得规划服务，传入发货单和履约方式，规划服务调用相应策略。示例策略返回下一站名称，接入业务时可由调用者根据计划继续处理。 [规划代码](src/main/java/io/github/middlewarelab/guicefulfillment/FulfillmentPlanner.java)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/guice-fulfillment-mapbinder/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、Guice 7.0.0 实测三项通过。测试使用真实的 Guice 注入器。

| 输入或模块配置 | 实测结果 |
| --- | --- |
| 发货单 `SHP-42`，选择 `PICKUP` | 下一站 `pickup-desk` |
| 同一发货单选择 `COURIER` | 下一站 `carrier-handoff` |
| 选择没有注册的 `LOCKER` | 规划服务报告缺少相应策略 |
| 两个模块注册 `PICKUP` | 创建注入器时抛出 `CreationException`，诊断包含 `DuplicateMapKey` 与冲突键 |

参阅 [Guice 7.0.0 发布记录](https://github.com/google/guice/releases/tag/7.0.0)。
