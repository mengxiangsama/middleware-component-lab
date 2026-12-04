# MyBatis + H2 JDBC：拿到发货头主键再写明细

## 解决什么问题，怎么使用

导入两个发货单时，同一个 SKU 可能分配给两张单据，数量也不同。应用若随意查询「最近插入」而不是拿到本次插入的主键，明细可能串单。这里让 MyBatis 用执行 INSERT 的 JDBC Statement 获取数据库生成值，并回填到对应头对象：000123 的 SKU-A 数量 2，000124 的 SKU-A 数量 5。

需要 JDK 21、curl 和 Maven Central 网络。示例使用 MyBatis 3.5.19 和 H2 2.3.232（内存），临时下载依赖，不读写共享 Maven 缓存：

```sh
sh labs/mybatis-shipment-generated-keys/verify.sh
```

## 接入步骤

1. 表头用数据库生成的主键，源引用号另列保存（文本前导零保留）；明细引用这个主键，并加业务所需的唯一约束和数量检查。
2. 用 `@Options(useGeneratedKeys = true, keyProperty = "id", keyColumn = "ID")` 将返回的键回填入当前参数对象。XML Mapper 对应项为 `useGeneratedKeys="true"`、`keyProperty="id"`、`keyColumn="ID"`。不同驱动列名、返回列和批量回填规则需单独验证。示例额外对比 `ExecutorType.BATCH`：插入先排队，显式 `flushStatements()` 后两个头对象才拿到键；flush 不等于提交，才用回填值写明细。
3. 在同一事务中按各个头对象拿到的键写明细，再提交。第二条明细失败时回滚整单；对象的 ID 仍可能非空，不能把它当作提交成功或将其直接用于重试。
4. 本例不依赖 `SELECT MAX(id)` 或单独查询会话最后编号，且没有假定主键连续。提交后以独立会话查询表头与明细的业务关系。

## 如何核对

同样的 SKU-A 在两个表头下数量不同，再加一条 SKU-B。独立连接在提交前查不到两张表的改动，提交后能核对 2 个表头和 3 条正确关联。第三个表头先拿到键并写第一行，第二行数量为 0 时回滚，两张表保持原状态。

随后用 H2 对照批处理：排队时 ID 都为空，flush 后分别回填但独立会话仍查不到。提交后核对 000126 和 000127 的同一 SKU 数量各为 3 与 4。未测试 MySQL、ProxySQL、其他驱动的批量回填或主从读。

[MyBatis Insert 与生成键](https://mybatis.org/mybatis-3/sqlmap-xml.html#insert-update-and-delete) · [MyBatis 3.5.19 Jdbc3KeyGenerator](https://github.com/mybatis/mybatis-3/blob/mybatis-3.5.19/src/main/java/org/apache/ibatis/executor/keygen/Jdbc3KeyGenerator.java)
