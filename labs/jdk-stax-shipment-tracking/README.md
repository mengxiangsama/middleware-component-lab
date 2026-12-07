# Java StAX：读完整的 XML 运单字段，保留前导零

**解决什么问题？** 承运商发送的 XML 中，一个运单号 `000021` 可以写成普通文本 `000` 加 CDATA `021`。流式读取接口可能分别报告两个文本事件。如果碰到第一个文本事件就返回，落库的是错误的 `000`。

**怎么用？** 当 `XMLStreamReader` 已经定位在契约里的纯文本字段起始标签，用 `getElementText()` 读完整内容。用命名空间 URI 和字段名共同识别元素，而非绑定某个前缀。后续游标停在字段结束标签，还要验证整条记录的结构再提交。

## 接入步骤

1. 用 `XMLInputFactory` 创建 reader，在解析设置中明确关闭不需要的 DTD 和外部实体能力。本示例使用合成运输协议，从一个已知根元素开始，输入在进入应用前还应受大小和来源限制。
2. 在字段起始事件调用 `getElementText()`。这个 API 用于只允许文本的元素；若合约需要子节点富文本，则不是同一规则。
3. 验证业务字段（示例仅接受 6–32 位十进制数字文本）、字段唯一性及剩余文档。不把运单号转为整数。坏结构应拒绝当前整条记录，不把解析到一半的内容落库。

## 实测

需要带编译模块的 JDK 21，无额外依赖：

```sh
java labs/jdk-stax-shipment-tracking/Tracking.java
```

- 用不同方式表示的同一个命名空间和运单值，均完整得到 `000021`。错误对照只读第一个事件得到 `000`。
- 错误命名空间、字段含内嵌标签、重复字段、空字段及文档末尾多出根元素均被拒绝。

只验证实际 JDK 解析合成 XML，不访问承运商、不测试供应商契约、生产导入或数据量峰值。参考 [Java 21 XMLStreamReader](https://docs.oracle.com/en/java/javase/21/docs/api/java.xml/javax/xml/stream/XMLStreamReader.html#getElementText()) · [XMLInputFactory](https://docs.oracle.com/en/java/javase/21/docs/api/java.xml/javax/xml/stream/XMLInputFactory.html)。
