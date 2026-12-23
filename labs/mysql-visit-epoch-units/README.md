# MySQL 首页访问：秒和毫秒并存时怎样验收日报

**解决什么问题？** 旧采集格式的 `create_time` 是秒，新格式是毫秒。直接把原数值跟秒级区间比较会漏新事件；按字符串位数猜会把声明错误的事件当成合规。首页看板尤其容易在北京时间零点附近对错日期。

**建议怎么使用？** 入口保留原值、来源和格式版本，按已确认契约统一成整数 Unix 毫秒，再按左闭右开的北京时间日区间过滤。未知格式、空值或不在业务有效期内的原值留待复核；未对齐的导入批次不发布零值或部分计数。已统一单位的表不要另做推断，直接用[业务时区日界](../../docs/scenarios/visit-pv-uv.md)。

1. 将来源+格式版本配置成不可回改的契约，例如 `homepage/v1=s`、`homepage/v2=ms`。本例只接受 2020 至 2029 UTC 的时间；这不是 Unix 时间通用限制。先按声明单位检查原始区间，再把有效秒值乘 1000；毫秒保持原值。不用浮点，也不对所有原值无条件乘 1000。旧版本记录用原契约重放，不能套用“当前单位”。字符串在接收端先严格解析成明确可接受的整数，本 SQL 的输入已是 `BIGINT`。
2. 在固定导入批次调用 [normalize.sql](normalize.sql)，将结果写暂存表；索引用 `epoch_ms`。原文、状态和复核源应保留。发现异常时暂不更新看板，在可信原件核对后新建纠正版再整批验收。脚本使用临时表与可控的修改作为对照，未实现正式批次切换。
3. 对 2026-12-23 北京时间，区间为 `epoch_ms >= 1797955200000 AND epoch_ms < 1798041600000`。用于生产时按业务日期及明确时区在应用侧生成两个界限；不要从数据库当前连接时区推导。若多来源允许独立发布，只冻结对应批次或范围，不必全站停发。

准备 MySQL 8.0 与官方客户端、Python 3.11+。在本机另启仅绑定 `127.0.0.1` 的**一次性**测试实例，示例用无密码实验 root，不能对着生产执行。假设临时端口为 33170：

```sh
mysql --no-defaults --protocol=tcp -h 127.0.0.1 -P 33170 -uroot \
  -e 'CREATE DATABASE lab_epoch_units'
python3 -B labs/mysql-visit-epoch-units/verify.py "$(command -v mysql)" 33170
```

[断言](verify.py)在独立连接建临时表。2026-12-23，OpenAI 托管 Linux x86_64、MySQL Community 8.0.46、Python 3.12.16。UTC 和东京会话对同一北京时间日区间都选出 3、4、5，其中 5 是最后一毫秒，下一天零点不计入。五条问题记录有未知版本、空时间、声明单位与数量级不符及超大值，导入批次拦截；按合成原件纠正后，8 条当日记录通过。只验单实例 SQL 与测试批次，不涉及实际采集、Quick BI 发布、批次写并发或大型表性能。

[MySQL 8.0 日期与时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [整数类型](https://dev.mysql.com/doc/refman/8.0/en/integer-types.html) · [临时表](https://dev.mysql.com/doc/refman/8.0/en/create-temporary-table.html)。
