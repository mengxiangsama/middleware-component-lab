# ShedLock：租约过期不会停止旧任务，结果还要做幂等

## 解决什么问题，怎么使用

两个 Spring 副本跑仓库日报。A 拿锁后卡住，超过 `lockAtMostFor`；B 可以拿到同名锁，但 A 并不会因此停止。只用 ShedLock 不能保证日报只写一次。让 JDBC 锁控制正常情况下的同名任务竞争，再用报表业务日期唯一键拦截重复写入。

需要 JDK 21、curl 和 Maven Central 网络。从仓库根目录执行：

```sh
sh labs/shedlock-jdbc-lease-expiry/verify.sh
```

脚本临时下载 ShedLock 7.12.0、Spring JDBC 6.2.19 和 H2 2.3.232；用两个独立 JDBC 提供者和一个读者观察真实锁表。没有 Docker 或共享 Maven 缓存。

## 在哪里接入

1. 配置 `JdbcTemplateLockProvider` 指向数据库，允许所有副本用同名任务锁。按官方建议使用 `usingDbTime()`；加入 Spring 代理的完整做法见 [正常持锁与跳过](../shedlock-jdbc/README.md)。实验直接调用 provider，便于控制何时持锁、何时完成。
2. `lockAtMostFor` 为故障兜底，应显著高于正常最长执行时间，另设任务超时、告警和必要的取消。别把租约过期当作对旧进程发的取消信号。这里故意让 A 的租约只有 3 秒，用锁存器让 A 还没结束。
3. 使用真实业务唯一键，例如本例「同一业务日期只留一份报表」。数据库插入冲突后按已处理返回，不再附带外部副作用。在已有多张表的任务中把唯一记录和业务修改纳入同一事务。
4. 唯一键至多保护同键不重复插入，不保证先进入数据库的是较新的 owner。若要允许重跑覆盖或阻止旧 owner 写更新，需在目标存储额外验证单调版本或 fencing token。此例不验证 fencing 或跨库副作用。

## 如何核对

- A 已持锁，B 第一次尝试拿不到。
- A 仍被锁存器卡住，租约按实际数据库时间到期后 B 拿到锁，独立连接看到 `worker-b`。
- B 先写成功；旧 A 后来仍然执行，但相同日期触发唯一约束，最终只有 B 的一条记录。

真实 H2 JDBC、ShedLock 锁 SQL 和两个工作线程；不测试 Kubernetes、数据库集群、Spring 定时触发、重启或不断续约。

[ShedLock 7.12.0 官方使用与时间说明](https://github.com/lukas-krecan/ShedLock/tree/shedlock-parent-7.12.0#usage) · [ShedLock JDBC 数据库时钟](https://github.com/lukas-krecan/ShedLock/tree/shedlock-parent-7.12.0#jdbctemplate)
