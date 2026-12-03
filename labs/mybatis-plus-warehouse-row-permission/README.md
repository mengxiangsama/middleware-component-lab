# MyBatis-Plus + H2 按员工仓库授权过滤发货单

同一商家下，东仓员工和西仓员工可能看到不同的发货单。发货页面继续调用同一个 Mapper。MyBatis-Plus 在 SQL 执行前加入员工有权查看的仓库范围，H2 执行实际查询并返回结果。

## 怎样接入

1. 引入 MyBatis-Plus 的 `mybatis-plus-jsqlparser:3.5.19`，将 `DataPermissionInterceptor` 注册到 `MybatisPlusInterceptor`。本例的解析器为 JSQLParser 5.4，独立运行时同时引入 `slf4j-api`。[完整依赖](pom.xml)
2. 调用 Mapper 之前，应用按已经认证的员工身份查出授权仓库。用 [WarehouseRowPermission](src/main/java/io/github/middlewarelab/datapermission/WarehouseRowPermission.java) 的 `withWarehouses(...)` 设置本次同步调用的范围。方法退出后清理上下文，嵌套调用退出时恢复外层范围。
3. `MultiDataPermissionHandler` 为 `shipment_order` 返回过滤条件。联合查询里该表的别名为 `s`，所以授权条件作用于 `s.warehouse_code`。仓库值来自服务端枚举，并用 JSQLParser 表达式构造。没有授权或上下文时，条件为 `1 = 0`。
4. [Mapper](src/main/java/io/github/middlewarelab/datapermission/ShipmentMapper.java) 自己保留发货状态、联表与排序条件。数据权限插件负责员工可看的业务行，多租户插件负责租户归属。数据库行级安全策略（RLS）由数据库执行。本例覆盖注册拦截器后的 Mapper 查询。

## 运行验证

在仓库根目录用 JDK 17 运行。测试自动启动 H2 2.5.252 内存数据库，首次需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/mybatis-plus-warehouse-row-permission/pom.xml clean test
```

| 员工或上下文 | 授权仓库 | 实测返回的发货单 ID |
| --- | --- | --- |
| `emp-east` | 东仓 | `[101, 103]` |
| `emp-west` | 西仓 | `[102]` |
| `emp-ops` | 东仓、西仓 | `[101, 102, 103]` |
| 无仓库授权的员工 | 空 | `[]` |
| 调用结束后再次直接查询 | 空 | `[]` |

同一个会话逐个切换员工范围，也验证了内层调用异常后恢复外层授权。查看测试日志里的 `Preparing` 可以核对追加条件，例如 `s.warehouse_code IN ('EAST')`。东仓的已取消发货单 104 仍由原有状态条件过滤。

## 官方资料

- [MyBatis-Plus 数据权限插件](https://baomidou.com/plugins/data-permission/) · [MyBatis-Plus 3.5.19 发行版](https://github.com/baomidou/mybatis-plus/releases/tag/v3.5.19)
- [MyBatis-Plus 多租户插件](https://baomidou.com/plugins/tenant/)
