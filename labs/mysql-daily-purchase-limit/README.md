# MySQL 同库：每日限购和跨天退回原额度

防止两个不同请求绕过限购，也防止凌晨取消旧单误放今天的名额。用 MySQL/InnoDB 把订单、买家每日用量、SKU 库存放进同一事务；订单记住当初占用的业务日。适用和替代方案见[下单场景](../../docs/scenarios/checkout-stock-reservation.md#每人每天限购跨天取消不动当天额度)。

## 运行

从仓库根目录：

```sh
sh labs/mysql-daily-purchase-limit/verify.sh
```

非 root Linux x86_64、Python 3.9+（需 `zoneinfo` 和系统时区数据）、pip、curl 和 dpkg-deb。脚本下载固定的 MySQL 8.0.46 与 libaio，安装 PyMySQL 1.1.2 到临时目录，启动回环 TCP/TLS，退出清理测试库和依赖，不需要 Docker。应用可用已有 MySQL 驱动，不需要把 Python 带进生产。

## 在下单服务接入

1. 先从服务端已认证的身份与活动规则取限购对象，验证数量，按明确业务时区计算日期。不要相信前端传的买家、时间或规则。示例以带时区的服务入单时间切北京时间日界。
2. 第一把锁是 `(member_id,request_key)` 订单标识。同键找到原单时核对关键请求参数，原样使用其业务日，不给新日期算第二次。重复键之外的错误不要当幂等成功。本例不持久化业务拒绝；如果要求同键一直返回同一次拒绝，需要另设计拒绝回执。
3. 再定位 `(member_id,sku,biz_day)` 日用量唯一行，条件 `used + qty <= cap` 未更新就回滚并返回限购。若库存条件更新失败也整笔回滚，包括新订单和额度行。不要在事务里等待外部支付或 HTTP。
4. 取消事务锁原单，只有待付款才用原日期扣减用量、归还库存、写已取消；取消重放不二次释放。如果原额度或库存记录异常，应回滚并对账，不能静默移到新日期。

## 2026-12-10 实测

OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL Community 8.0.46/InnoDB、PyMySQL 1.1.2。合成规则：每人每 SKU 每北京时间日 1 件，待付款占用，取消返还。

| 场景 | 输出 |
| --- | --- |
| 同用户同日 A/B 两个不同请求，库存原有 3 | 独立连接发生真实额度行等待（`performance_schema.data_lock_waits`）；A 成功，B 因额度被拒，库存剩 2，库内只有 A |
| 23:59:59.999 到 00:00:00 | 跨日重试 A 仍返回昨天原单；新键 C 可用今天名额 |
| 次日重复取消昨天 A | 昨天用量 0、今天用量 1，库存只返 1；当天新键 D 仍限购 |
| 缺货与不同买家 | E 缺货不留额度或订单；不同买家使用同请求键 C 有独立的订单和额度 |

验证 [代码](verify_limit.py)、[DDL](schema.sql)。只验证单 SKU 库内流程，不含支付、HTTP、Spring/MyBatis、限购政策确定、规则改版、多 SKU、跨库、连接中断或负载。MySQL [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [DML 上锁范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html) · [锁等待表](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html) · [8.0.46 官方源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。
