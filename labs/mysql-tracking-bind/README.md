# 运单已按文本落库，为什么按一个号码查到两张？

**解决什么问题？** 导入时完整保留了 `000042`、`42` 和两个相邻长运单号。Java 查询却把运单作为 Long 绑定；数字与字符串隐式比较可能匹配多行。这会让发货核对串票，甚至把错误记录交给后续改单或导出。

**建议怎么使用？** 承运商运单是标识符，不是金额。导入、API、Java DTO、Mapper 和 MySQL 全链路用原始文本；同一承运账户下使用文本运单号精确查找。SQL 使用参数绑定，不拼接 SQL。授权范围仍需在服务端校验，不靠运单本身判断。

## 怎么接入

- 数据库列用 `VARCHAR`，校对大小写、前导零和空格是否属于业务身份，再选择比较规则。本例是 `utf8mb4_0900_bin`，组合主键 `(account_id,code)`，同号不同承运账户允许存在。线路外部还有子单或标签签发版本时按实际身份增加主键字段。
- 查询 `WHERE account_id=? AND code=?`，JDBC 用 `setString(2, trackingCode)`；MyBatis 可写 `code = #{trackingCode,jdbcType=VARCHAR}`，同时保证 Java 属性是 `String`。MyBatis 配置这里只给接入写法，示例验证的是 Connector/J，未跑 Mapper。
- 如果历史入口已经把号转成 JSON 数字、JavaScript Number 或 Long，不要通过再转字符串「补救」；已经丢掉的前导零或位数应从可信原件恢复。若接口声称只允许另一套规范化编码，也要先核对映射与冲突，不对文本列整列转数字去匹配。
- 联调检查具体主键而不只看总数。查到 0 行按缺失处理；多行停止并核查参数类型、账户条件和数据契约，不取第一条。按 MySQL 与 JDBC 的实际版本、预处理模式验收，默认配置变化时重跑。

## 运行

需要 Linux x86_64 非 root、JDK 21（含 `keytool`）、Python 3。脚本在独立目录启动 MySQL 8.0.46，使用 Connector/J 8.4.0 与临时测试 CA，查询账户只有测试表的 SELECT 权限，不接生产数据库。

```sh
sh labs/mysql-tracking-bind/verify.sh
```

[Java 查询与预处理对照](TrackingLookup.java) · [MySQL 表、行及账户](run.py)。用同一承运账户内的 `000042`、`42`，以及 `9007199254740992`、`9007199254740993` 比较。另一账户故意存了相同号码，用于确认不串账户。

[MySQL 类型转换](https://dev.mysql.com/doc/refman/8.0/en/type-conversion.html) · [JDBC PreparedStatement](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/PreparedStatement.html) · [Connector/J 8.4.0 源码](https://github.com/mysql/mysql-connector-j/tree/8.4.0)。

### 实测输出

2026-12-24 北京时间 05:00，OpenAI 托管 Linux x86_64、OpenJDK 21.0.13.1、MySQL 8.0.46、Connector/J 8.4.0。客户端模拟与服务端预处理均实测；后者通过 `Com_stmt_execute` 确认真正执行。两种模式 `setLong` 都匹配了同账户两条，`setString` 查到正确的一条，错账户和不存在的编号未混入。未测真实承运商、MyBatis、历史数据迁移或性能。

```text
serverPrep=false: setLong 42 -> [000042, 42]; setLong 9007199254740992 -> [9007199254740992, 9007199254740993]
serverPrep=false: setString exact -> [000042] and [9007199254740993]; other account excluded
serverPrep=true: setLong 42 -> [000042, 42]; setLong 9007199254740992 -> [9007199254740992, 9007199254740993]
serverPrep=true: setString exact -> [000042] and [9007199254740993]; other account excluded
```
