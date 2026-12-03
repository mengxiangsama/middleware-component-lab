# Micronaut + Java 按承运商绑定报价配置

## 项目中解决什么问题

结算服务给同一件包裹查询不同承运商的报价时，每家有独立的起步价和每公斤费率。Micronaut 可以把同一配置前缀下的每一组绑定成独立的 Java 对象，再为每组配置创建一个同名报价客户端。业务从已选的承运商代码取得对应实例，增加同类型承运商时可新增一组配置。

## 怎么一起用

1. 使用 JDK 25，引入 `io.micronaut:micronaut-context:5.2.27`，并在 Maven 编译器中加入同版本的 `micronaut-inject-java` 注解处理器。编译时生成 Bean 定义，运行时由 `ApplicationContext` 加载。
2. 在应用的 `application.properties` 下按名称配置承运商。示例测试用相同的属性名和值构建本地上下文。

   ```properties
   shipping.carriers.express.base-fee-cents=950
   shipping.carriers.express.per-kilogram-cents=180
   shipping.carriers.economy.base-fee-cents=450
   ```

3. `@EachProperty("shipping.carriers")` 为每个承运商创建一个 `CarrierQuoteSettings`，`@Parameter` 取得配置组名。构造器把费用绑定为整数分，起步价必填，每公斤费率缺省为 75 分。
4. `@EachBean(CarrierQuoteSettings.class)` 创建继承同名限定符的 `CarrierQuoteClient`。例如用 `context.getBean(CarrierQuoteClient.class, Qualifiers.byName("economy"))` 取得经济渠道的实例，并用 `quote(2)` 查询两公斤报价。接入承运商 SDK 时，可以用同一组配置绑定各自的账户、区划等参数。示例报价用本地公式计算。

## 运行与验证

在仓库根目录使用 JDK 25 执行。

```bash
./mvnw -B -ntp -f labs/micronaut-carrier-quote-config/pom.xml clean test
```

在 macOS ARM64、OpenJDK 25、Micronaut Core 5.2.27 实测两项用例全部通过。

| 验证内容 | 实测结果 |
| --- | --- |
| 两组配置、两份 Bean，分别查询两公斤的报价 | `express` 是 1,310 分，`economy` 是 600 分，省略的费率只在 `economy` 使用默认值 |
| 获取未知承运商的 Bean | 报 `NoSuchBeanException` |
| `incomplete` 配置组只填写每公斤费率 | 请求其实例时报缺少 `shipping.carriers.incomplete.base-fee-cents`，完整的 `express` 组仍可报价 |

参阅 [Micronaut Core 配置和依赖注入指南](https://docs.micronaut.io/5.2.x/core/)、[`@EachProperty` 官方说明](https://github.com/micronaut-projects/micronaut-core/blob/v5.2.27/src/main/docs/guide/config/eachProperty.adoc)、[`@EachBean` 官方说明](https://github.com/micronaut-projects/micronaut-core/blob/v5.2.27/src/main/docs/guide/config/eachBean.adoc) 和 [5.2.27 发布说明](https://github.com/micronaut-projects/micronaut-core/releases/tag/v5.2.27)。
