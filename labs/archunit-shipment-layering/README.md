# ArchUnit + JUnit 校验发货模块的 Java 包依赖

## 项目中解决什么问题

查询发货状态时，应用层通过领域接口 `ShipmentStatusSource` 读取状态，存储实现可以由装配代码注入。若应用层直接调用具体存储类，替换存储方式就需要改动用例。ArchUnit 在构建时读取 Java 字节码，把这些包依赖规则变成 JUnit 测试。

## 怎么一起用

1. 引入测试依赖 `com.tngtech.archunit:archunit:1.5.1`。用 `ClassFileImporter.importPackages(...)` 导入发货模块编译后的类。
2. 用 `layeredArchitecture()` 将包映射成 Web、Application、Domain、Persistence 四层，再用 `whereLayer(...)` 规定允许的依赖方向。

   | 来源包 | 允许依赖的其他层 |
   | --- | --- |
   | `web` | `application` |
   | `application` | `domain` |
   | `persistence` | `domain` |
   | `domain` | 无 |

3. 在 JUnit 中调用 `rule.check(classes)`。本例将规则范围限定为定义好的四层，校验这些层之间的字节码依赖。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/archunit-shipment-layering/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、ArchUnit 1.5.1 实测两个测试通过。正常代码通过包依赖规则，查询发货单 42 得到 `READY`。第二个测试导入故意越层的测试类，断言 ArchUnit 报出应用层 `DirectShipmentLookup.find(long)` 直接调用持久化层 `InMemoryShipmentStatus.statusOf(long)`。

参阅 [ArchUnit 1.5.1 发布说明](https://github.com/TNG/ArchUnit/releases/tag/v1.5.1)、[ArchUnit 使用指南](https://www.archunit.org/userguide/html/000_Index.html) 和 [分层规则的依赖范围源码](https://github.com/TNG/ArchUnit/blob/v1.5.1/archunit/src/main/java/com/tngtech/archunit/library/Architectures.java)。
