# MySQL InnoDB：通知号超宽不能截断后判重

**解决什么问题？** 支付通知收件箱用字节键去重，但写入用了 `INSERT IGNORE`。本例中 9 字节的 `NOTICE01X` 被截成 8 字节的 `NOTICE01`，占用另一条通知本来合法的键。后来真的 `NOTICE01` 到达却被当成重复，收件箱还保留着第一笔的交易号。

**怎么使用？** 先按渠道合同确定最大字节数和原号等价规则，让 `VARBINARY` 容纳全部合法 ID。入口按实际编码校验字节长度，普通 `INSERT` 保持会话严格模式。只对唯一键冲突分支读取原记录，核对同商户完整原号和业务载荷，匹配才算重投；不匹配进冲突队列，不当成功。

## 接入步骤

1. 在已经过验签和输入解析的入口取得原通知号。比如约定 UTF-8 的接口，用编码后的字节数，不用 Java 字符数；JDBC 用 `setBytes` 绑定。示例上限只有 8 字节，是为了便于重现，不是渠道规范。
2. 收件表用 `PRIMARY KEY (merchant, notification)`；多个渠道共用一张表时加入渠道。保持普通 `INSERT`，并在实际运行连接确认 `@@SESSION.sql_mode` 含严格模式。校验失败要可见，不使用 `IGNORE` 将其降级。
3. 只对收件唯一键的 1062 判重；库里若另有唯一键，也要核对冲突的是哪一条。例程只比交易号；真实入口还需要核对不可变的订单、币种、金额等。第二笔合格交易及真实入账见[支付回调方案](../../docs/scenarios/payment-notify-idempotency.md)；本实验不发货或操作余额。

Linux x86_64 非 root，需 Python 3、pip、curl、dpkg-deb、sha256sum。仓库根执行：

```sh
sh labs/mysql-notification-key-width/verify.sh
```

## 实际结果

2026-12-24，托管 Debian 13 x86_64、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2，回环 TCP/TLS。[实际 SQL 与断言](check.py)。

| 路径 | MySQL 结果 | 收件箱结果 |
| --- | --- | --- |
| 严格会话 + `INSERT IGNORE` | 超宽返回影响 1 行、警告 1265；合法键随后影响 0 行、警告 1062 | 合法键已被占用，关联 T-WRONG |
| 严格会话 + 普通 `INSERT` | 超宽直接报 1406 | 没有占用任何键 |
| 入库前验字节 + 严格插入 + 冲突读回 | 空号、三个 UTF-8 字共 9 字节、9 字节 ASCII 均拒；合法 8 字节接收 | 保留 T-RIGHT；重放、异交易冲突、另一商户同号各自处理 |

实验用单连接合成收件箱，只读回本表，不涉及真实验签、渠道、并发事务、JDBC 或迁移历史。MySQL、驱动和数据目录全在本轮临时目录，结束停止实例并删除；没有 JAR 或镜像。

资料：[二进制字段与长度](https://dev.mysql.com/doc/refman/8.0/en/binary-varbinary.html) · [INSERT 官方语法及 IGNORE](https://dev.mysql.com/doc/refman/8.0/en/insert.html) · [MySQL 8.0.46 字段实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/field.cc)。
