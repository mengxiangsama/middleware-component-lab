# Java JAXP + XSD 校验承运商发货清单

## 这个组件在项目中解决什么问题

承运商通过 XML 发送发货清单。XML 能解析并不代表合同正确：重复运单会把运费加两次，漏字段或用小数提交「分」也会让对账失真。JAXP 的 `SchemaFactory` 编译对应承运商版本的 XSD，DOM 解析器先验证整份 XML，通过后才提取运单 ID 和运费。

预期效果是合法清单返回两笔运单、合计 200 分，任何无效清单都不返回待落库的列表。

## 怎么使用

1. 使用含 `java.xml` 和 `jdk.compiler` 的 JDK 21，不需要第三方依赖。按服务端配置的承运商和协议版本加载一份随应用部署的可信 [XSD](manifest-v1.xsd)，使用 `SchemaFactory.newSchema()` 编译。示例只接受版本 1 的命名空间，不根据来件中的任意链接动态下载 Schema。
2. 在 [入口](ManifestValidation.java) 中启用命名空间，把编译出的 `Schema` 设到 `DocumentBuilderFactory`，每次解析创建自己的 builder 和错误处理器，明确把校验错误抛回调用方。示例禁止外部 DTD 和 Schema 获取，也不允许 DOCTYPE。
3. XSD 用 `xs:unique` 限制同一清单内运单 ID 唯一，用 `xs:nonNegativeInteger` 表达整数分。解析全部成功才提取业务记录；运费进 Java `BigInteger`，不经过浮点。真实系统应另行限定请求大小和金额上限，并用业务层做跨清单去重、身份校验与入库事务。

从仓库根目录执行：

```sh
java labs/jaxp-carrier-manifest-schema/ManifestValidation.java \
  labs/jaxp-carrier-manifest-schema/manifest-v1.xsd
```

## 怎么核对结果

Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1 下运行真实 JAXP 解析与 XSD 校验。正常清单核对 ID、金额及顺序，拒绝路径核对 SAX 校验异常和行号。

| 输入 | 实测结果 |
| --- | --- |
| S-101 为 120 分、S-102 为 80 分 | 得到两条明细和 200 分；随后再次送入正常清单，仍成功 |
| 同一清单重复 ID，或 ID 仅为空白 | 拒绝整份清单 |
| 漏运费、负运费、小数运费、版本命名空间不匹配 | 各自拒绝，不产生业务明细 |

本例验证单份清单，不连接承运商、不写数据库，不声明覆盖所有 XML 安全设置或协议变更。若清单协议允许同一个运单下面有多个包裹，应按其业务键调整唯一约束，不把合法包裹误判为重复运单。

- [JAXP 验证 API](https://docs.oracle.com/en/java/javase/21/docs/api/java.xml/javax/xml/validation/package-summary.html) · [SchemaFactory](https://docs.oracle.com/en/java/javase/21/docs/api/java.xml/javax/xml/validation/SchemaFactory.html) · [OpenJDK 验证测试](https://github.com/openjdk/jdk/tree/jdk-21-ga/test/jaxp/javax/xml/jaxp/unittest/validation)
