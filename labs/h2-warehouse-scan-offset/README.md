# H2 TIMESTAMP WITH TIME ZONE：发货扫码的当地 09:00 不一定相同

## 这个组件在项目中解决什么问题

上海与东京的两张运单，扫描仪都写「当地 09:00」。若只保存当地时钟，按时间重放时会把两笔误认成同时；按 UTC 截止核对时也无法知道哪笔已发。要为事件保存可比较的绝对时间，并保留输入偏移以供复核。

## 怎么使用

1. H2 事件列用 `TIMESTAMP WITH TIME ZONE`，Java 绑定、读取都用 `OffsetDateTime`；示例通过 JDBC 指定 `Types.TIMESTAMP_WITH_TIMEZONE`。对照普通 TIMESTAMP 只存 `LocalDateTime` 的当地显示值，不能把它当跨区事件排序主键。
2. UTC 查询边界也绑定为带偏移的值，不拼一个缺时区的字符串。找不晚于业务时段时，应根据合同决定边界是否包含；本例用严格小于。带小数秒的扫码导出见[截止与续页](#scan-cutoff)。跨事件同一瞬间要有另一个稳定的排序键。
3. 通过独立连接按事件时间排序、按 UTC 筛选并读取偏移。H2 这里保留偏移，不保存 IANA 地区名。若业务要求还原原始地区或以当地日期取数，需要另存地区规则；不要把 H2 表现当成其他数据库的通用契约。

```sh
# JDK 21、curl 和 sha256sum；H2 只使用独立内存库。
sh labs/h2-warehouse-scan-offset/verify.sh
```

Debian 13 x86_64 / OpenJDK 21.0.13.1 / H2 2.5.252 实跑：两笔当地值都是 09:00；读取连接改成 -04:00，类型读回仍是上海 +08:00、东京 +09:00。真实排序按东京 00:00Z、上海 01:00Z；00:30Z 截止时只有东京。未验证原数据库迁移、地区规则变更或真实仓库。

[H2 数据类型](https://h2database.com/html/datatypes.html#timestamp_with_time_zone_type) · [H2 2.5.252](https://github.com/h2database/h2database/tree/version-2.5.252)

<a id="scan-cutoff"></a>
## 截止前最后一笔与同一瞬间的第二票为何会漏？

[发货扫码明细导出](../../docs/scenarios/shipment-header-pagination.md#scan-cutoff)每行代表一个扫码事件。上海 08:00 的 A 和东京 09:00 的 B 是同一瞬间。若第一页结束在 A，下一页只取更晚时刻，B 会被跳过。另一票 C 比 00:30Z 早 1 纳秒，写入默认精度列后却与截止点相等。

写入端和导出端都用 `OffsetDateTime`。有纳秒数据时用 `TIMESTAMP(9) WITH TIME ZONE`，已舍入的历史值要从原始记录恢复。固定本次导出的截止点，第一页仅用 `scanned_at < ?`。后续页用 [next](Verify.java) 的条件，两个时间参数都绑定上一页末行的完整时刻，最后绑定不可变且唯一的扫码事件号。

```sql
WHERE scanned_at < ?
  AND (scanned_at > ? OR (scanned_at = ? AND id > ?))
ORDER BY scanned_at, id
FETCH FIRST 1 ROW ONLY
```

每页一行用于暴露边界。导出成功后再推进游标，失败用原游标重读，接收端按批次和事件号去重。若允许并发补录，先冻结批次或使用一致快照，避免漏掉排在游标前的新事件。本例仅覆盖固定数据集，未验并发补录、外部写入去重或 MySQL 时间精度。

从仓库根运行 [verify.sh](verify.sh)，需 JDK、curl 和 sha256sum。2026-12-25，macOS 26.5 arm64、OpenJDK 25、H2 2.5.252 两次独立运行均输出以下两行，原偏移读取和排序回归通过。D 恰在截止时刻。

```sh
sh labs/h2-warehouse-scan-offset/verify.sh
```

```text
default C rounded to cutoff; timestamp-only after A=[C]
nanosecond pages=[A,B,C]; retry after A=B; D excluded
```

[H2 时间比较](https://github.com/h2database/h2database/blob/version-2.5.252/h2/src/main/org/h2/value/ValueTimestampTimeZone.java) · [官方测试](https://github.com/h2database/h2database/blob/version-2.5.252/h2/src/test/org/h2/test/unit/TestTimeStampWithTimeZone.java) · [类型文档](https://github.com/h2database/h2database/blob/version-2.5.252/h2/src/main/org/h2/res/help.csv)
