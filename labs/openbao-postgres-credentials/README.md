# OpenBao + PostgreSQL 发货查询的短期数据库凭据

## 在项目中解决什么问题

发货看板只需读发货状态。OpenBao 根据应用身份颁发有租约的 PostgreSQL 用户名和密码，PostgreSQL 用固定的业务角色约束该临时用户的读写范围。任务结束时可以撤销这次租约，停止用同一凭据建立新连接。[数据库 Secrets Engine](https://openbao.org/docs/secrets/databases/) · [租约](https://openbao.org/docs/concepts/lease/)

`看板取得受限令牌 → OpenBao 签发 PostgreSQL 短期凭据 → JDBC 数据源或 psql 连接 PostgreSQL`

## 怎么使用

1. 先建好表和数据库角色。[setup.sql](setup.sql) 中的 `shipment_reader` 是 `NOLOGIN` 角色，只获得 `inventory.shipments` 的读取权限。用有 `CREATEROLE` 的专用账号 `bao_issuer` 管理临时账号，并授予它把 `shipment_reader` 分配给临时角色的权限。[PostgreSQL GRANT](https://www.postgresql.org/docs/17/sql-grant.html)
2. 用 `bao secrets enable database` 启用引擎，配置 `database/config/shipments` 使用 `postgresql-database-plugin`，只允许 `shipment-read` 这个 OpenBao 角色。再配置 `database/roles/shipment-read`，将默认 TTL 设为 60 秒、最大 TTL 设为 120 秒。把下面两条语句分别填入 `creation_statements` 和 `revocation_statements`。[PostgreSQL 插件](https://openbao.org/docs/secrets/databases/postgresql/) · [数据库 API](https://openbao.org/docs/api/secret/databases/)

   ```sql
   CREATE ROLE "{{name}}" LOGIN PASSWORD '{{password}}'
     VALID UNTIL '{{expiration}}' IN ROLE shipment_reader;
   DROP ROLE IF EXISTS "{{name}}";
   ```

3. 应用使用只允许读取 `database/creds/shipment-read` 的 OpenBao 令牌，见 [application.hcl](application.hcl)。用响应中的用户名和密码创建 PostgreSQL 数据源，保留租约 ID 供运维回收。切换凭据时，先用新租约建立连接池，再把新请求切到新池，让旧请求处理完成并关闭旧池。需要立即回收时，由具备权限的一方用租约 ID 调用 `POST /v1/sys/leases/revoke`，传 `sync: true` 等待撤销完成。[OpenBao 策略](https://openbao.org/docs/concepts/policies/) · [Lease API](https://openbao.org/docs/api/system/leases/)

本例的撤销语句会删除数据库角色，阻止用原凭据发起新握手。已认证的连接可能仍在运行，应用应主动关闭旧连接池中的连接。需要主动结束数据库会话时，另外评估撤销语句、终止权限和业务中断范围。[PostgreSQL 角色删除](https://www.postgresql.org/docs/17/sql-droprole.html)

## 怎么运行和验证

准备 macOS 或 Linux、Python 3.10+ 和 Docker。从仓库根目录运行以下命令。

```sh
python3 -B -u labs/openbao-postgres-credentials/verify.py
```

脚本启动独立的 Docker 网络。PostgreSQL 供容器内的测试客户端访问，TCP 连接用 SCRAM 校验密码。OpenBao 只把临时 HTTP 端口映射到 `127.0.0.1`，使用内存存储和测试初始化密钥。脚本结束时移除容器和网络，测试输出只显示版本、业务结果和错误码。部署到项目环境时启用 TLS，用运维流程管理存储和解封密钥，并让应用通过自己的认证方式取得受限令牌。[OpenBao 安装与镜像](https://openbao.org/docs/install/) · [初始化 API](https://openbao.org/docs/api/system/init/) · [PostgreSQL 客户端认证](https://www.postgresql.org/docs/17/auth-pg-hba-conf.html)

2026-12-03 实测通过，环境为 macOS 26.5 ARM64、Python 3.13.7、Docker Engine 27.3.1、OpenBao 2.7.3 和 PostgreSQL 17.12。脚本中的两个镜像均按摘要固定。

| 阶段 | 核对结果 |
| --- | --- |
| 应用令牌访问数据库配置，再申请凭据 | 配置读取返回 HTTP 403，申请凭据返回 60 秒租约。 |
| 临时用户读写发货记录 | 订单 101 读到 `READY`。同一用户使用错误密码时认证失败，正确登录后尝试修改得到 PostgreSQL SQLSTATE `42501`。 |
| 同步撤销请求完成 | PostgreSQL 中临时角色消失，旧凭据尝试新连接时认证失败。 |
| 检查撤销前已经建立的连接 | 同一条连接仍可执行 `SELECT 1`。 |

[运行代码](verify.py) · [OpenBao 2.7.3 发布记录](https://github.com/openbao/openbao/releases/tag/v2.7.3) · [PostgreSQL 官方镜像](https://hub.docker.com/_/postgres)
