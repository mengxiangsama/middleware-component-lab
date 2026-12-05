# jOOQ + H2：批量导入用嵌套事务跳过冲突组

## 解决什么问题，怎么使用

仓库一次导入多组明细。某组第一行已暂存，第二行才发现重复；如果只忽略错误，第一行可能留在库里。如果外层直接回滚，前后两组合法数据也一起丢失。用 jOOQ 的嵌套事务，让这一组全部撤回，其他组按规则继续，最终由外层一次提交。

需要 JDK 21、支持并行下载的 curl 和 Maven Central 网络。在仓库根目录执行：

```sh
sh labs/jooq-h2-shipment-nested-transaction/verify.sh
```

实验用 jOOQ 3.21.10、H2 2.5.252 和两条真实 JDBC 连接，退出时清理临时依赖。

## 在哪里接入

1. 在已选定的事务提供器下，用 `DSLContext.transaction(cfg -> …)` 开启外层，外层 SQL 始终由 `DSL.using(cfg)` 执行。默认 JDBC provider 支持时使用 JDBC savepoint 实现嵌套。
2. 进入要整体跳过的一组时，用上一步的事务 DSL 再开启 `transaction(nested -> …)`，组内 SQL 使用 `DSL.using(nested)`。让落库错误抛出该嵌套回调后再捕获，才能让 provider 看见错误并回到保存点。不要在组内吞掉错误。
3. 只跳过业务规则明确允许的错误。本例只接受 H2 重复主键的 SQLState 23505；其余异常继续抛出，避免将网络、事务或库故障误当坏数据。外层不继续处理时整体回滚，不把暂存结果算已提交。

## 如何核对

- 组 1 合法、组 2 写一行后遇重复，保存点撤销组 2；外层内只见组 1，独立连接尚什么都看不到。第 3 组合法，外层提交后独立连接只见两组合法数据。
- 第二次实验中内层失败未经外层处理，外层之前新增的那行也回滚。两个先前已提交的合法组保持不变。
- 实验把每组压缩成少量记录以核对事务边界，不覆盖 Spring/JTA、其他数据库驱动、多租户或外部副作用。真正组标识与明细约束应按业务建模。

[jOOQ 事务管理示例](https://www.jooq.org/doc/latest/manual/sql-execution/transaction-management/) · [jOOQ 3.21.10 源码](https://github.com/jOOQ/jOOQ/tree/version-3.21.10)
