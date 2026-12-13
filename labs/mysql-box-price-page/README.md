# MySQL 8.0：按访客有效价全局排序后分页

库内先按当前访客算出同一份列表有效价，再按状态、价格、ID 排序后分页。若按原价先取 2 个，原本排第三但券后只卖 ¥9 的箱子不会进入首页；不能在当前页内补救。

## 运行与核对

Linux x86_64 非 root，需 Python 3、pip、curl、dpkg-deb。仓库根：

```sh
sh labs/mysql-box-price-page/verify.sh
```

共享脚本校验并解包固定的 MySQL 8.0.46 服务端与 libaio，安装 PyMySQL 1.1.2；启动新数据目录、只绑定本机回环、证书校验，退出后精确清理。2026-12-13 在托管 Debian 13.7 x86_64、CPython 3.12.16 实测：

| 路径 | 结果 |
| --- | --- |
| 先按公开价截断，再按券后价排序 | 错误的会员首页：21、31 |
| 先算价后分页 | 游客 21、31；会员 101 为 11（¥9）、21；会员 102 为 41（真实 ¥0）、21（较贵的券不覆盖 ¥10） |
| 同一短事务，两个 ¥10 跨页 | 首屏 11、21，续页 31、41，末页 51；即将开售的 ¥1 仍在可售商品后，隐藏的免费箱子不入榜 |
| 另一连接提交报价改动 | 11 从 ¥9 变 ¥10.50，41 从 ¥15 变 ¥2。旧快照续页仍 31、41；新连接使用旧续页是 31、11，重复 11 并漏掉已移到续页之前的 41；重刷首页 41、21 |

`page.sql` 为驱动参数版本，`verify.py` 内建表、合成数据及会话；二者使用 MySQL DECIMAL 与 InnoDB，没有真实优惠、数据库大表计划、HTTP 签名游标或跨请求固定结果。不同会员的固定快照或报价版本没有发布机制。单连接的 `REPEATABLE READ` 对照不能搬到跨页 HTTP 长事务。[接入与取舍](../../docs/scenarios/box-list-price-view.md#mysql-price-page) · [MySQL LIMIT 排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)

<a id="versioned-price-cursor"></a>

## Java JDBC：在同一快照核对代号和行

```sh
sh labs/mysql-box-price-page/verify.sh --versioned-jdbc
```

另外需 JDK 21（含 `keytool`）。验证固定 Connector/J 8.4.0 摘要后下载使用；`verify_versioned.py` 导入隔离实例的 CA。2026-12-13 在托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、Connector/J 8.4.0、真实 MySQL 8.0.46 InnoDB 回环 TLS 实测：

- 先获得会员 101 的 v1 游标（11、21）；游客和会员 102 不能使用。模拟写回滚后仍是 v1。
- v1 续页请求已经读到代号；另一连接将变价与升 v2 一起提交。这个请求继续读同一 v1 快照，返回 31、41（¥15）；下一请求读到 v2，返回 `RESTART`、零行和空续页。刷新读到 41、21。
- 对照改用 READ COMMITTED。读代号 v2 后另一连接提交 v3，再查询看到的是 v3，返回 31、41，其中 41 已在 v2 首屏出现；新的 RR 请求正确拒绝 v2 游标，刷新 v3 首屏变成 11、21。
- 测试借用 [固定排序 SQL](page.sql)，游标使用 Java 内部类型；`RESTART` 不是实际 HTTP 状态码。全局代号仅作为小数据集示意，不承诺生产吞吐、CDN、真实券资格或其他服务都能原子发布。

[场景与限制](../../docs/scenarios/box-list-price-view.md#versioned-price-cursor) · [JDBC Connection](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html) · [Connector/J TLS](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-security.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)
