# 钱包流水同名「充值」，统计不能按展示名合并

**解决什么？** 自助充值代码 4 有 500 个最小货币单位，合作方入账代码 11 有 100；旧界面都叫「充值」。新版本改中文描述、调整 Java 枚举顺序，或读到尚未认识的 99，都不能改历史记账或悄悄把金额算进「自助充值」。

**怎么用？** MySQL 存明确、不可随版本重用的业务码、币种、最小货币单位和记账时备注。Java 枚举显式持有代码，另映射当前语言的标签；将原始代码与历史备注一同作为读侧事实。指标需要合并时用明确、可审核的分类映射，不依赖中文或枚举位置。

1. 接入账户流水查询：从业务授权确定租户和账户，预编译绑定两者。对账取原码、币种、有符号最小单位金额、原备注；当前显示文字由 API/UI 当下映射，不覆盖记账描述。备注不是分类键，也不要向未授权受众显示可能敏感的原备注。
2. SQL 先按租户与账户过滤，再按 `event_code, currency` 分组；金额不要用浮点或跨币种相加。Java 从 `SUM` 取精确值，再做受检范围转换。跨账户统计时同样要分别验证授权、资产口径和汇总范围。
3. 读到未知码仍保留原码、金额与可见的审计信息，使用「未知类型 (99)」等回退文案。写入命令只接受其支持的代码，不把未知码归作充值。本例只验证识别结果，不是实际写入命令处理。
4. 业务要「自助充值」时，本例显式选 4，CNY 得 500。若财务确认 11 也归到某个合并指标，可单独定义新映射并标明口径与生效时间；别从同名标签推导。只有标签的历史行先做可追溯对账，不按当前标签反填。持久映射表适用于映射由业务维护时；版本化发布在此未实测。

## 运行及核对

从仓库根执行 `sh labs/mysql-wallet-event-codes/verify.sh`。需非 root、Linux x86_64、JDK 21（java、keytool）、Python 3/pip、curl、dpkg-deb 与 sha256sum。下载校验固定 Connector/J 8.4.0 与隔离 MySQL 发行物；例程用仅可读数据库账号、回环端口和隔离 CA，不需 Docker。应用最小依赖是 `com.mysql:mysql-connector-j:8.4.0`；不需要 Maven 运行实验。生产连接应验证证书和主机身份，例程用本地临时 CA 的 `VERIFY_CA`，不意味着生产可省略主机校验。

[表结构与合成流水](fixture.sql) · [实际 JDBC 查询与断言](WalletCodes.java) · [隔离测试入口](check.py)。2026-12-15 OpenAI 托管 Debian 13 x86_64、JDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46、Connector/J 8.4.0。CNY 代码 4、11、99 分别为 500、100、30；USD 代码 4 的 20 单独保留。同名错误汇总 600；自助充值按显式规则得 500。重排枚举及改显示名后历史字段不变，其他租户及账户不入结果。未接真实账本、命令写入、历史数据迁移、语言包更新服务、导出或 BI。

官方资料：[Java Enum](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Enum.html) · [Connector/J 语句](https://dev.mysql.com/doc/connector-j/en/connector-j-usagenotes-statements.html) · [MySQL 8.0.46 源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。
