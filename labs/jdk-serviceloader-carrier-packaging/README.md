# JDK ServiceLoader：合并 JAR 后别让一个承运商悄悄消失

**解决什么问题：** 出库服务用同一个运费接口加载东、西仓承运商。开发时三个 JAR 独立放在 classpath 上，两套适配器都可用；上线打成单 JAR，如果用后一份 `META-INF/services` 覆盖前一份，东仓实现类虽然还在包里，运行时却找不到它。

**怎么使用：** 把实现类的全限定二进制名字逐行写到 `META-INF/services/服务接口全名`，运行用 `ServiceLoader.load(接口.class)` 创建适配器，按业务地区选而不是依赖加载顺序。组装单 JAR 时合并服务描述文件；若构建工具重新定位类，工具也要改写描述里的类名。启动时核对已启用仓区都有且只有一个适配器，缺少就拒绝服务，别静默选别仓运费。

```sh
sh labs/jdk-serviceloader-carrier-packaging/verify.sh
```

依赖 JDK 21 与 POSIX shell。实际编译并组装 JAR，逐一启动 Java：

| classpath | 实测 |
| --- | --- |
| 核心 + 东仓 + 西仓分包 | 东仓 900 分，西仓 1500 分 |
| 类都在，服务描述被覆盖的单包 | 只发现西仓，启动拒绝 |
| 保留两行服务描述的单包 | 两仓均返回对应运费 |

OpenJDK 21.0.13.1 / Linux。本例只覆盖 classpath 资源合并，不测 JPMS 模块声明、Maven Shade 自身、容器或真实承运商。若实际用 Shade，可按官方说明为服务描述启用 `ServicesResourceTransformer`，并对最终构件跑同样的启动检查。

[Java ServiceLoader](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/ServiceLoader.html) · [OpenJDK 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/ServiceLoader.java) · [Maven Shade 资源变换器](https://maven.apache.org/plugins/maven-shade-plugin/examples/resource-transformers.html#ServicesResourceTransformer)
