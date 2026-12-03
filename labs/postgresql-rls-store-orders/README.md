# PostgreSQL 行级安全隔离共表发货订单

多个商家共用一张发货订单表。即使人工 SQL 或 Mapper 查询遗漏商家条件，也希望各商家只能读取和修改自己的订单。PostgreSQL 可以在表上启用 Row-Level Security（RLS），用数据库连接的实际角色决定每一行能否被访问。

| 组件或角色 | 在项目中的分工 |
| --- | --- |
| PostgreSQL RLS | 对访问订单表的 SQL 应用行策略。用 `USING` 检查已有行，用 `WITH CHECK` 检查新增行或更新后的行。 |
| `orders_owner` | 持有表和策略，由迁移账号部署，设置为 `NOLOGIN`。 |
| `shop_a` 与 `shop_b` | 各自登录 PostgreSQL，获得订单表的读、新增和更新权限，策略把可操作的行限制在对应商家。 |

## 接入步骤

1. 用迁移账号建立独立的表所有者、业务角色和订单表。实验让 `shop_id` 与数据库角色名一致，并给订单表的 `shop_id` 加非空约束。实际业务的商家 ID 与账号分开时，可以让受控映射维护二者的关系。[建表及授权 SQL](setup.sql)
2. 对订单表启用 RLS，显式配置角色及两种检查。应用按已认证的商家身份取得对应业务角色的连接。跨商家操作需要各自的受限连接，连接池中的实际数据库身份应与当前业务请求匹配。[PostgreSQL 行级安全策略](https://www.postgresql.org/docs/19/ddl-rowsecurity.html)
3. DAO 可继续保留商家条件来表达业务范围。RLS 检查同样作用于直接连接数据库执行的 SQL。本实验使用 `psql` 直接登录两个普通角色，已有 MyBatis-Plus 教程展示应用侧如何给 SQL 加租户条件。[MyBatis-Plus 多租户示例](../mybatis-plus-tenant-id/README.md#租户隔离)

```sql
ALTER TABLE shipment.orders ENABLE ROW LEVEL SECURITY;

CREATE POLICY store_orders ON shipment.orders
    FOR ALL TO shop_a, shop_b
    USING (shop_id = current_user::text)
    WITH CHECK (shop_id = current_user::text);
```

`GRANT` 授予表权限，RLS 在此基础上限定实际可读可写的行。超级用户和具有 `BYPASSRLS` 的角色绕过此策略，表所有者默认也绕过。业务角色保持非所有者且无 `BYPASSRLS`。操作整张表的 `TRUNCATE` 也由表权限控制，本实验未向商家角色授予该权限。[RLS 适用范围](https://www.postgresql.org/docs/19/ddl-rowsecurity.html)

## 运行与验证

准备 Python 3.8+ 和 Docker。从仓库根目录执行。

```sh
docker pull postgres:19.0-alpine3.24@sha256:cac45fb483caee3668946088a1c0532db89d5285c28dbfeac889b4068296e06f
python3 -B labs/postgresql-rls-store-orders/verify.py
```

脚本在独立容器中用临时文件系统存放 PostgreSQL 数据，给三个测试账号随机生成密码。通过容器内 `127.0.0.1` 建立 TCP 会话，核对真实登录角色、表所有者及是否启用行级检查。容器没有外部网络或宿主端口映射，退出时清理本次容器与临时数据。

| 操作 | 核对内容 |
| --- | --- |
| 两个商家分别执行无商家条件的 `SELECT` | A 只读到 101，B 只读到 202。 |
| A 执行不带 `WHERE` 的 `UPDATE` | 只返回 A 的 101，状态改为 `SHIPPED`。 |
| A 插入两笔不同归属的订单 | 属于 A 的 303 提交成功。插入归属 B 的 404 被拒绝，SQLSTATE 为 `42501`。 |
| 错误事务退出后重新连接 | A 看到 101 和 303，B 仍只看到状态为 `PACKED` 的 202。 |

2026-12-03 在 macOS ARM64、Docker Engine 27.3.1 和 PostgreSQL 19.0 上实测。失败的插入在独立事务中运行，`psql` 遇到策略错误以非零码退出，连接关闭后回滚该事务。两个角色重新读到的结果验证了各自的可见范围和提交状态。

## 官方资料

- [PostgreSQL 19.0 发布说明](https://www.postgresql.org/docs/release/19.0/) · [PostgreSQL Docker 官方镜像](https://hub.docker.com/_/postgres)
- [CREATE POLICY](https://www.postgresql.org/docs/19/sql-createpolicy.html) · [SQLSTATE 错误码表](https://www.postgresql.org/docs/19/errcodes-appendix.html)
