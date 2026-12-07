# H2：换一个 JDBC 连接后，测试发货数据为什么没了

**解决什么问题：**集成测试先用 JDBC 连接写发货单，关闭建库连接，然后业务方法再借一个连接读。命名的 H2 内存库通常只维持到最后一条连接关闭。URL 看起来没变，重新连接却可能建出一个同名空库。

**怎么使用：**短用例可保持初始化连接，直到相关验证都结束。需要模拟连接池收掉并重建连接时，用独立唯一的内存库名称和 `DB_CLOSE_DELAY=-1` 跨越无连接时段；仅允许在本次测试库结束时 `SHUTDOWN`，避免测试夹具留到同 JVM 里的后续测试。以 `IFEXISTS=TRUE` 打开只想读已经建立的库，避免把意外新建当成功。

1. 准备 JDK 21、curl，从仓库根运行 `sh labs/h2-shipment-fixture-lifetime/verify.sh`。脚本以真实 H2 2.5.252 运行两个随机命名的本地内存库。
2. 默认：重叠的 JDBC 连接能读同一运单 2 件，全部关闭后 IFEXISTS 报不存在。带保留配置：全部关闭再重连仍读到 7 件。
3. 验证完成后对本轮专用库执行 SHUTDOWN，再次 IFEXISTS 失败。保留配置不会让测试内存库变成程序重启后仍在的数据库。

Debian 13 / OpenJDK 21.0.13.1 / H2 2.5.252。只测同 JVM、同驱动下的内存生命周期，无外部 H2、文件库、Canal 位点或真实连接池。

[H2 内存库](https://h2database.com/html/features.html#in_memory_databases) · [SET DB_CLOSE_DELAY](https://h2database.com/html/commands.html#set_db_close_delay) · [H2 2.5.252 Database 源码](https://github.com/h2database/h2database/blob/version-2.5.252/h2/src/main/org/h2/engine/Database.java)
