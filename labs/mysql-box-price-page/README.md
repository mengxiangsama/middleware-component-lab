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
