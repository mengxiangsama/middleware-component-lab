# Apache Avro 用 decimal 传递发货费用

发货服务把运费更正事件发给对账服务时，两边需要以相同的金额精度读取正费用、冲减和零费用。用 Avro `decimal` 定义字段精度和小数位，Java 端用 `BigDecimal` 表示金额，发送前就能发现与约定不符的金额。

| 组件 | 在项目中的用法 |
| --- | --- |
| Avro Schema | 用 `bytes` 的 `decimal` 逻辑类型定义 `amount`，本例 `precision=8`、`scale=2`，保留币种字段。 |
| Java 发货生产者 | 用 Avro `GenericDatumWriter` 和 `DecimalConversion` 生成二进制事件。 |
| Java 对账消费者 | 使用同一份字段合约，通过 `GenericDatumReader` 读取 `BigDecimal`，再参与汇总。 |

## 接入步骤

1. 将 [Schema](src/test/resources/shipment-fee.avsc) 纳入发货事件契约。在用相同精度的小数记录不同币种时，应用还需按自身需要选择合适的币种规则。
2. 引入 [Apache Avro 1.12.2](pom.xml)，在 Java 的 `GenericData` 注册 `Conversions.DecimalConversion`。生产者向记录传入 `BigDecimal`，用二进制编码器输出。
3. 消费者使用该 Schema 和已注册的转换器读取。金额超出小数位或精度限制时，可以在发布前处理写入异常。

## 运行与验证

在仓库根目录用 JDK 17 运行。本实验直接核对 Avro 二进制编码和解码步骤。

```sh
./mvnw -B -ntp -f labs/avro-shipment-fee-decimal/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/avrodecimal/FeeDecimalTest.java) 实际跑了以下输入。

| 输入 | 实测结果 |
| --- | --- |
| `138.40`、`-12.30`、`0.00` | 序列化后按相同两位小数还原，发货单号和币种完整返回。 |
| `49.999` | 三位小数无法按本例两位小数的契约写入，抛出 `AvroTypeException`。 |
| `1000000.00` | 超过本例 8 位精度，写入时同样抛出 `AvroTypeException`。 |

## 官方资料

- [Avro Decimal 逻辑类型](https://avro.apache.org/docs/1.12.0/specification/#decimal)
- [Avro Java DecimalConversion](https://avro.apache.org/docs/1.12.0/api/java/org/apache/avro/Conversions.DecimalConversion.html)
