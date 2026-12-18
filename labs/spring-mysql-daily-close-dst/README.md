# Spring Scheduling + MySQL：夏令时切换时仓库日报不漏、不重复

## 这个组件在项目中解决什么问题

柏林仓约定每天当地 02:30 核对运费并生成一份封账结果。秋天这半小时会出现两次，按触发时间戳去重会把同一天入两次；春天当地没有 02:30，单靠这个 cron 会跳过整天。要让每仓每个当地封账日只成功一次，而且能找回没有触发的日期。

## 怎么使用

1. 可以改业务时间就避开切换小时。必须维持 02:30 时，明确仓库 IANA 时区（如 `Europe/Berlin`）和业务规则。本例选重叠时较早的一个时刻，缺失时选跳变后的第一个合法时刻（03:00，而不是用 JDK 的隐式偏移得到 03:30）。任务日志记录 UTC 触发时刻、当地封账日和所用时区。
2. 在 Spring 项目用 `@Scheduled(cron = "0 30 2 * * *", zone = "Europe/Berlin")` 做快速唤醒；另用独立周期扫描或补跑入口，按预期封账日列表找已到截止但未成功的具体日期。不要用「当天系统时间」替代旧任务的目标日期。扫描和实时触发走同一个提交方法；找不到已确认的输入就不封账。
3. 在 MySQL 建结果表，用 `PRIMARY KEY (warehouse, close_day)` 做最终防重。本例在一条 `INSERT ... SELECT` 里从已确认输入生成结果；已有主键则不重复写。若真实任务还写账本和发事件，须把同库变更与 Outbox 放同一事务；不靠计划时刻或分布式锁代替业务唯一键。历史更正另设计版本或冲正流程。

Spring Framework 5.3.31 提供 `org.springframework:spring-context`（及传递依赖）；JDBC 使用 `com.mysql:mysql-connector-j:8.4.0`。运行依赖 Linux x86_64 非 root、JDK 21、Python 3、curl、dpkg-deb 和下载网络：

```sh
sh labs/spring-mysql-daily-close-dst/verify.sh
```

[Java 代码和 SQL](Verify.java)运行真实 `CronExpression.next(ZonedDateTime)`，然后把返回的触发点和显式补扫送入真实 MySQL；[启动器](verify.py)只连接自己启动的临时实例。生产 JDBC 用可验证服务端身份的 TLS；脚本的回环 TLS 仅用于隔离测试。

## 结果和边界

Debian 13.7 x86_64 / JDK 21.0.13.1 / Spring Framework 5.3.31 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB：

- 2026-10-25，两个当地 02:30 分别对应 UTC 00:30 和 01:30。按触发点记账的错误对照共 ¥26.90；按仓库和当地日只记 ¥13.45。
- 2026-03-29，cron 跳到次日，独立补扫到当地 03:00 时封账 ¥11.20；提前一秒不写，次日重放不重记。缺确认输入不写，最终两天共 ¥24.65。
- 实验用固定日期输入，不等待真实调度时间；没有启动 Spring 容器、验证注解实际触发、多实例竞争、常驻补扫器或产生真实运费。用户需要根据业务定义补扫窗口和节假日处理。

参考：[Spring CronExpression](https://docs.spring.io/spring-framework/docs/5.3.31/javadoc-api/org/springframework/scheduling/support/CronExpression.html) · [Spring 官方测试](https://github.com/spring-projects/spring-framework/blob/v5.3.31/spring-context/src/test/java/org/springframework/scheduling/support/CronExpressionTests.java) · [MySQL InnoDB INSERT 锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html)。
