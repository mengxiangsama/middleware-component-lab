# MySQL 首页访问日报：北京时间零点不随连接切换

**解决什么问题：** 首页埋点保存 UTC Unix 秒，日报按北京时间自然日。用 `DATE(FROM_UNIXTIME(visited_at))` 过滤，查询连接的时区变了，零点附近访问就跑到前一天或后一天；同一天两张看板可能给出不同数字。

**怎么使用：** 报表入口按已约定的业务时区先算本日零点和下一日零点对应的 Unix 秒，把两个整数和页面标识作为参数交给 MySQL。左闭右开：含本日零点，不含次日零点，不依赖查询会话时区。总访问按行计数，登录用户按会员去重，游客只计次数。

## 最小接入

- 本例列 `visited_at` 是 Unix 秒，且一行代表一次有效访问。毫秒列使用毫秒边界；如果实际列是 DATETIME/TIMESTAMP，先确认保存与连接转换语义，不能直接换上整数查询。
- Java 可用 `day.atStartOfDay(businessZone).toEpochSecond()`，结尾用 `day.plusDays(1).atStartOfDay(businessZone)` 再换算；不要对有夏令时的业务日加固定 86400 秒。实例用固定 UTC+08:00 复现当前业务口径，不测试其他日期时区规则。
- MySQL 的 `(page, visited_at)` 索引用于按页面与时间范围过滤。多天日报可逐日保存明确边界；跨日登录人数必须在完整区间去重，不能把每日 UV 相加。空查询结果只说明该范围未读到记录；确认采集齐全后才能标为零，待入库或缺报单独标识。
- 用数据库名字时区计算也可行，但先校验时区表和转换结果；不能把缺时区规则返回的 NULL 当成 0 次访问。固定会话时区也是替代方案，前提是每次归还、借用和变更后都受控。

```bash
sh labs/mysql-home-visit-day/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-home-visit-day/verify.sh
```

依赖 Linux x86_64 非 root、Python 3、curl、dpkg-deb 和网络。脚本隔离启动 MySQL 8.0.46，不接已有数据；SQL 在 [report.sql](report.sql)，边界和夹具在 [check.py](check.py)。

## 怎么核对

真实 MySQL 会话为 +00:00 时，旧查询得到总访问 2、登录 UV 2、游客访问 0；会话改成 +09:00 后为 5、3、1。传入北京时间整数边界，两边都是 **4 次访问、2 位登录用户、1 次游客访问**。本日零点计入，次日零点不计入，测试无记录区间为 0。另测新实例没装名字时区规则时转换为 NULL。未验证 Quick BI、ClickHouse、真实埋点、实际采集完整性、跨夏令时或性能。

参考：[MySQL 日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [MySQL 时区配置](https://dev.mysql.com/doc/refman/8.0/en/time-zone-support.html) · [MySQL 官方 timezone 测试](https://github.com/mysql/mysql-server/blob/8.0/mysql-test/t/timezone.test)。
