# H2 TIMESTAMP WITH TIME ZONE：发货扫码的当地 09:00 不一定相同

## 这个组件在项目中解决什么问题

上海与东京的两张运单，扫描仪都写「当地 09:00」。若只保存当地时钟，按时间重放时会把两笔误认成同时；按 UTC 截止核对时也无法知道哪笔已发。要为事件保存可比较的绝对时间，并保留输入偏移以供复核。

## 怎么使用

1. H2 事件列用 `TIMESTAMP WITH TIME ZONE`，Java 绑定、读取都用 `OffsetDateTime`；示例通过 JDBC 指定 `Types.TIMESTAMP_WITH_TIMEZONE`。对照普通 TIMESTAMP 只存 `LocalDateTime` 的当地显示值，不能把它当跨区事件排序主键。
2. UTC 查询边界也绑定为带偏移的值，不拼一个缺时区的字符串。找不晚于业务时段时，应根据合同决定边界是否包含；本例用严格小于。跨事件同一瞬间要有另一个稳定的排序键。
3. 通过独立连接按事件时间排序、按 UTC 筛选并读取偏移。H2 这里保留偏移，不保存 IANA 地区名。若业务要求还原原始地区或以当地日期取数，需要另存地区规则；不要把 H2 表现当成其他数据库的通用契约。

```sh
# JDK 21、curl 和 sha256sum；H2 只使用独立内存库。
sh labs/h2-warehouse-scan-offset/verify.sh
```

Debian 13 x86_64 / OpenJDK 21.0.13.1 / H2 2.5.252 实跑：两笔当地值都是 09:00；读取连接改成 -04:00，类型读回仍是上海 +08:00、东京 +09:00。真实排序按东京 00:00Z、上海 01:00Z；00:30Z 截止时只有东京。未验证原数据库迁移、地区规则变更或真实仓库。

[H2 数据类型](https://h2database.com/html/datatypes.html#timestamp_with_time_zone_type) · [H2 2.5.252](https://github.com/h2database/h2database/tree/version-2.5.252)
