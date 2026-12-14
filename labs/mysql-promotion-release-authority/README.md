# 活动文案旧备份恢复，怎样防止新版回退？

**解决什么问题？** 实例恢复了以前的磁盘备份。它包含语法完全正确的 v3，但活动其实已发布 v4。只检查本机文件能否渲染，无法发现回退。

**怎么用？** 把生效版本、正文摘要与经过审批的整份语言包放进**独立于实例备份**的 MySQL 发布表。同一事务提交这三项。Java 订阅方冷启动向权威库按范围读取同一行；本机缓存只有版本和摘要同时相符才用，否则用库中经校验的正文。没有可信记录时不显示两条提示，不能用未经批准的远端旧配置填补。

1. [表与 Java 验证](ReleaseCheck.java)用作用域作为主键、数值版本号、32 字节 SHA-256 与精确正文。部署中范围应包括环境、命名空间、配置组、配置键与语言。第一次登记由有权限的发布者执行，不允许消费者自动建版本。示例固定一个范围。
2. **发布端**先用 [已有 Java 模板契约](../jdk-localized-template-reload/Verify.java)完整校验，再锁同一作用域更新；小版本拒绝、同版同正文重放、同版异文待核对。坏正文不会推进版本。摘要是内容校验，不代替发布审批、权限或数字签名。
3. **读端**只给权威库查询权限：读同一行核对摘要和正文，启动时按已提交版本渲染。若采用 Nacos，可用回调通知刷新，但不能仅凭回调里的版本号授权新文案。本方案增加权威库依赖；若只需要同机重启且备份不会回退，可沿用原本地方案。若希望库或网络故障仍展示，须先制定可接受的最长旧版本窗口，本例不自动回退。

```sh
sh labs/mysql-promotion-release-authority/verify.sh
```

需 Linux x86_64 非 root、JDK 21（含编译器与 keytool）、Python 3.12/pip、curl、dpkg-deb。命令验证 Connector/J 8.4.0、以隔离回环 MySQL 8.0.46 InnoDB 和 JDBC TLS 运行两个独立 JVM。2026-12-15（北京时间），托管 Debian 13 / OpenJDK 21.0.13.1 / CPython 3.12.16 / PyMySQL 1.1.2 实测：

| 验证要点 | 核对结果 |
| --- | --- |
| 先批准 v3，再批准 v4 | 旧 v3 拒绝，完全相同的 v4 重放，换文案但版本仍 v4 列为冲突，坏 v5 不生效 |
| 新 JVM 打开仍然有效的旧 v3 文件 | 本地校验可渲染 v3，但在权威记录约束下，横幅与详情都从 v4 正文渲染「minimum 1.234,50; sisa 12,34」 |
| 文件标 v4 但正文不同、或者范围没有审批记录 | 正文不同不用该文件；范围未审批则不渲染 |

未启动 Nacos，不含审批系统、轮询或实时多节点切换、网络失联注入和数据库灾备。MySQL 与旧文件若一起回滚，也不提供防倒退保证。参考 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[Connector/J TLS](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-security.html) 与 [JDK MessageDigest](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/security/MessageDigest.html)。
