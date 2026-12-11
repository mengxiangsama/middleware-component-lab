# 报表箱子编号很长，点第二行为什么查到了第一行？

**解决什么问题？** 同一个“箱子详情”功能有两行，箱子编号只差 1，MySQL 存的是正确的两个 BIGINT。Java 接口把编号发成不带引号的 JSON 数字后，JavaScript 可能把两个编号当成同一个。汇总金额看起来仍正常，点第二行却可能拿到第一行的明细。

**怎么用？** 数据库保持数值主键，Java DTO 将标识字段声明为 `String`，在**序列化前**从完整 `long` 转成十进制字符串。前端用字段原样构造行键、筛选和请求；同名功能可以排在一起，不能把功能名当唯一编号。后端验收到的是十进制**文本**且在约定范围，再转成长整型绑定 SQL 参数。访问量和金额仍按自己的数值契约输出，不随标识字段一起转成文字。

## 接入到项目

1. **MySQL → Java。** 使用 JDBC `ResultSet.getLong("box_id")` 读本例的正数有符号 BIGINT。遇到 `BIGINT UNSIGNED` 超过 Java `Long.MAX_VALUE`，或本来就允许前导零的业务编号，须另定契约和参数类型，不照抄本例。
2. **API → 页面。** 在 DTO 用 `record BoxRow(String boxId,String functionName,long visits,long paidCents)`；`Long.toString` 后再用 Jackson 输出。原始响应应当有 `"boxId":"9007199254740993"`，不是 `"boxId":9007199254740993`。旧客户端若依赖数字字段，考虑新增字符串字段或版本化接口，并确认真实消费者改用新字段；不靠页面 `String(已有数字)` 或 `BigInt(已有数字)` 修复已经舍入的值。
3. **点击 → 查明细。** 前端按功能名分组或排序，行键与回传 `boxId` 用原字符串，不经过 `Number`、`parseInt`。Java 按 JSON token 类型拒绝裸数字，按正值 ASCII 十进制规范校验，并用 `Long.parseLong` 检查溢出。按实际授权店铺，使用 `WHERE shop_id=? AND box_id=?` 与 JDBC `setLong`；示例不把索引列在谓词中转换为文本。[Java 与 SQL](Verify.java) · [JavaScript 点击对照](drilldown.mjs)。
4. **定位现网时查四处。** 对比数据库中的编号、网络响应的原始文本、点击时的传参、后端实际绑定值。若是在 Quick BI 数据集使用，给用于筛选的标识字段配置为文本维度并验证联动使用同一个文本列；ClickHouse 源查询可将 ID 投影为文本，但是中间处理不能转回数字。不要看到页面上两个相同显示值就先改库存归属或访问归因；本例未连接 Quick BI、ClickHouse 或浏览器。

## 运行并核对

```sh
sh labs/mysql-jackson-box-drilldown/verify.sh
```

Linux x86_64 非 root、JDK 21（含 keytool）、Node.js（原生 `JSON.parse`）、Python 3＋pip、curl、sha256sum、dpkg-deb。脚本临时下载并校验 [JAR 清单](artifacts.txt)，启动本轮 MySQL，只回环 TCP/TLS，并在 Java 启用 CA 验证；JSON 经子进程标准输入/输出交接，无 HTTP 服务器。

| 两条合成记录，同一个功能组 | 实测 |
| --- | --- |
| MySQL/JDBC 读出相邻编号 ...992、...993 | JDBC 两个原始 long 都准确；查看 JSON 原文能看到第二个完整编号。 |
| Jackson 用数字发送、Node 普通 JSON.parse | 两个点击传回同一个编号；MySQL 真查询均得到 110 分，第二行点错。 |
| Jackson 用字符串发送、原样回传 | 两个筛选键独立，同组照常展示；各自查到 110 分和 220 分，组内金额仍是 330 分。 |
| 缺字段、null、裸数字、指数、非规范前导零、超出 long | 接收端拒绝，合法的有符号 64 位上限通过解析。不把这项格式校验当用户授权。 |

2026-12-11 托管 Debian 13 x86_64 / OpenJDK 21.0.13.1 / Connector/J 8.4.0 / Jackson 3.3.0 / Node.js 24.24.0 / 真实 MySQL 8.0.46。此前 [Java/Node 长订单号例程](../node-json-java-order-id/README.md)只验证字节和索引；本例进一步把点击参数真绑定回数据库查询。未验证 Spring HTTP 序列化配置、不同浏览器、Quick BI 线上传输、XLSX、真实权限或实际支付。

[JSON 数字互操作范围](https://www.rfc-editor.org/rfc/rfc8259.html#section-6) · [ECMAScript JSON.parse](https://tc39.es/ecma262/multipage/structured-data.html#sec-json.parse) · [Jackson Databind](https://github.com/FasterXML/jackson-databind) · [Quick BI 字段配置](https://www.alibabacloud.com/help/en/quick-bi/user-guide/detail-processing)。
