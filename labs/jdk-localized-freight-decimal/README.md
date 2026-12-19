# Java DecimalFormat 导入运费：整串解析也不代表分组正确

## 这个组件在项目中解决什么问题

承运商给的是欧元账单，模板用德语数字格式：`1.234,50` 表示 1234 欧元 50 分，`17,49` 表示 17 欧元 49 分。有一行错写成 `17.49`，JDK 的宽松解析把点当作分组符，得到 1749 欧元。另一个坏分组 `12.34,56` 甚至能被读完整串。目标是坏批不替换上一版，合法的 `0,00` 照常登记。

## 怎么使用

1. JDK 21，无额外依赖。根据**已批准的承运商模板版本**确定德语格式和独立 `currency` 列为 EUR，不按当前设备语言或字符串长相猜。要求 ASCII 数字、非负、可有正确三位分组、必须两位小数；本例最多 9 位整数，不接收货币后缀或负数。若承运商支持冲账，应为负值另定合同，不照搬此限制。
2. 在导入适配层、转分之前先用 [Verify.java](Verify.java) 的模板规则校验整串。显式用 `Locale.GERMANY` 建立 DecimalFormat，并打开 `setParseBigDecimal(true)`；通过 ParsePosition 检查消费完整。再用 `movePointRight(2).longValueExact()` 得到分，不走 double。每批新建解析器，不在多线程间共享。
3. 先暂存全部行，核对同批的文本运单标识。遇到不符就保留上一版、反馈错行，不能解释成 0，也不擅自改分隔符。示例在内存中验证整批；接 MySQL 时将通过的批次统一提交，并按原业务键处理重投。

最小调用：

```java
long value = cents(new Row("000042", "EUR", "1.234,50"), parser());
// 123450 欧分
```

## 怎么核对结果

```sh
java -Duser.language=en -Duser.country=US labs/jdk-localized-freight-decimal/Verify.java
java -Duser.language=zh -Duser.country=CN labs/jdk-localized-freight-decimal/Verify.java
```

Debian 13 x86_64、OpenJDK 21.0.13.1。显式德语解析不受这两个 JVM 默认区域影响。宽松对照：`17,49 USD` 只读前半，`17.49` 被读成 1749，而 `12.34,56` 全串被读成 1234.56。严格批次拒绝包括这些在内的 10 种错误，旧版保持 1200 分；合法新批 3 票共 125199 欧分，其中一票确实为零。

未读供应商真实文件、未做汇率转换、未联调数据库或写入并发。本例只验证入库前的金额及逐票暂存检查。

[Java 21 DecimalFormat](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/DecimalFormat.html) · [NumberFormat.parse](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/NumberFormat.html) · [OpenJDK 数字格式测试](https://github.com/openjdk/jdk21u/tree/master/test/jdk/java/text/Format/NumberFormat)
