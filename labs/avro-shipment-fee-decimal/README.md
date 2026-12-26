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

<a id="fee-decimal"></a>
## 运费为什么变成十倍，怎样在入账前拦住？

[发货对账](../../docs/scenarios/shipment-reconciliation-freshness.md#fee-decimal)固定使用人民币 decimal(8,2)。生产者改成三位小数后，138.400 的底层整数是 138400，消费者按两位解释就会得到 1384.00。规范要求精度和小数位匹配，本次 Java 读取消费端未主动拒绝这个反例。

消费入口调用 [FeeReader.read](src/test/java/io/github/middlewarelab/avrodecimal/FeeReader.java)，传入单条原始二进制记录、实际写入 Schema 和本地读取 Schema。先核对记录名、字段类型、精度与小数位，再检查发货单号、币种、金额和消息是否读完。写入 Schema 应从可靠的消息版本映射取得，未知版本暂停处理。把当前模板同时传给两端无法识别历史数据的真实小数位。

从仓库根按上方 Maven 命令运行，检查 FeeDecimalTest 三项通过。2026-12-26，macOS 26.5 arm64、OpenJDK 25、Avro 1.12.2，使用 javac --release 17 与 JUnit Console 1.12.2 两次运行。关键输出如下。

```text
unchecked 138.400 -> 1384.00; scale, precision and trailing byte blocked; corrected 138.40
```

两端都改三位也拒绝。另验精度扩大、非人民币、空白发货单号和尾随字节。纠正后读回 138.40。错误契约重试不会自行修复，需保留原消息及版本，核实金额后重发。落账前另用唯一调整事件号去重，避免并发重放或把同一票的多笔调整合并。已入账错额按账本记录核对后冲正。未验证版本服务、消息投递、并发落账或冲正。

[规范](https://avro.apache.org/docs/1.12.0/specification/#decimal) · [转换源码](https://raw.githubusercontent.com/apache/avro/release-1.12.2/lang/java/avro/src/main/java/org/apache/avro/Conversions.java) · [上游用例](https://raw.githubusercontent.com/apache/avro/release-1.12.2/lang/java/avro/src/test/java/org/apache/avro/TestDecimalConversion.java)
