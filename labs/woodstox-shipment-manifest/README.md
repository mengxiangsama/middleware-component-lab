# Woodstox 逐条读取仓库 XML 发货清单

承运商可能定期交付包含大量运单的 XML 清单。导入程序可用 Woodstox 逐条读取，按批写入暂存区。读完并校验整个文件后，再将该批导入标记为可用。文件传输中断时，操作人员可以查到解析位置并处理本次暂存记录。

| 组件 | 在项目里的用法 |
| --- | --- |
| Woodstox | 提供 StAX 实现，通过 JDK 的 `XMLStreamReader` 顺序读取标签，提取每张单的编号与包裹件数。 |
| Java 导入程序 | 按 XML 命名空间定位元素，每读完一条有效运单就交给批处理回调；示例每两条写一次。 |
| 项目的暂存表 | 用导入 ID 隔离文件，为同一次导入记录各批明细，等解析到文档结尾后才把导入标记为可用。JUnit 用内存列表验证这个调用时机。 |

## 接入步骤

1. 引入 [Maven 依赖](pom.xml) `com.fasterxml.woodstox:woodstox-core:7.3.0`，从文件或对象存储打开输入流。示例的清单合同使用 `urn:example:shipment-manifest:1` 命名空间。
2. 用 [ManifestReader](src/test/java/io/github/middlewarelab/woodstox/ManifestReader.java) 创建游标。用 `nextTag()` 与 `require()` 确认根节点及子节点，逐项校验运单 ID、正整数包裹件数和当前运单的结束标签。
3. 接收回调时将记录放入小批次。达到批次上限后写入暂存区并清空内存批次。读到整份文档结尾后写入余批，再更新导入状态。若处理失败，按导入 ID 清理或保留这次暂存记录供排查。
4. 调用方用 `try` 关闭原始输入流。捕获 `XMLStreamException` 后可从 `getLocation()` 取行号；每份文件使用独立的游标和导入 ID。

## 运行与验证

准备 JDK 17。在仓库根目录运行以下命令。

```sh
./mvnw -B -ntp -f labs/woodstox-shipment-manifest/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/woodstox/ManifestReaderTest.java) 用实际 Woodstox 游标核对以下结果。

| 场景 | 实测结果 |
| --- | --- |
| 五张运单和 12 件包裹 | 批次大小依次为 2、2、1，最终一次标记为可用。 |
| 第三张运单未闭合 | 前两张已暂存，读取抛出解析异常，可用导入数为 0。 |
| 首张运单件数为 0 | 错误含运单 ID 及第 2 行位置，暂存为空。 |

## 官方资料

- [Woodstox 安装与 StAX 用法](https://github.com/FasterXML/woodstox#usage)
- [Woodstox 发布记录](https://github.com/FasterXML/woodstox/blob/main/release-notes/VERSION)
- [JDK 17 XMLStreamReader](https://docs.oracle.com/en/java/javase/17/docs/api/java.xml/javax/xml/stream/XMLStreamReader.html)
