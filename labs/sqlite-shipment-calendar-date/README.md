# SQLite 发货日期：拒绝不存在的 2 月 30 日，不让它串到 3 月

**解决什么问题？** 承运方传回的文件用日历日作为发货分组。把 `date()` 返回非空当成合法性检查，SQLite 3.55.0 会放过 `2026-02-30`；按转换后的日期汇总时，它会被记到 3 月 2 日。只写 `CHECK(date(day) = day)` 也不够：月为 13 时函数返回 NULL，SQLite 的 CHECK 不会因 NULL 而失败。预期是坏行让本批登记全部撤销，已提交的旧批不受影响。

**怎么使用？** 若模板约定本地发货日是公历 `YYYY-MM-DD`，原样绑定文本，要求完整数字格式、年份从 0001 起、转换并规范化后仍等于原文，用 `IS` 让 NULL 与非空原文不相等，同时加 `NOT NULL`。入库后按已验的原日历文本分组，不重新按 UTC 推算。模板交付的是时间戳时，应另定来源/业务时区，再由服务端计算发货日。

## 接入与运行

1. 用 Python 3.12 的内置 `sqlite3` 运行，无第三方依赖。示例 DDL 使用 SQLite 3.37+ 的 STRICT，实测见下方。
2. 在暂存入账位置使用 [schema.sql](schema.sql)，用参数绑定文件中的原始编号和日期。示例使用单来源票号；多来源需用已确认的承运账户和票号联合身份。
3. 用一个事务提交小批；遇到 NOT NULL、CHECK 或主键冲突，不能在同一事务内吞掉异常后继续提交。报出文件行号和原始内容、更正后重交；示例拒绝重复主键，不提供已提交批次的同内容成功回执。
4. 若主应用使用 MySQL，应参照其日期类型及 SQL 模式，服务入口也可用 JDK 的 [严格日期解析](../jdk-strict-settlement-date/README.md)。不要把本例 SQLite SQL 当 MySQL DDL；既有错日应核对原文件，不能按转换后的日期猜回原文。

```bash
python3 -B labs/sqlite-shipment-calendar-date/verify.py
PYTHONOPTIMIZE=1 python3 -B labs/sqlite-shipment-calendar-date/verify.py
```

2026-12-20，Linux x86_64 / CPython 3.12.16 / SQLite 3.55.0。真实 SQLite 先验两个宽松对照，再验证 10 种坏输入，每一次都保留旧票 P0、已暂写的 P1 被回滚。修正后，2024-02-29 有 1 票、2026-02-28 有 2 票；重交不增加票数。仅在内存库运行合成数据，未读取实际发货文件、联调 MySQL、核对生产日报或验证多个写者。

官方依据：[SQLite 日期函数](https://sqlite.org/lang_datefunc.html) · [CHECK 约束](https://sqlite.org/lang_createtable.html#check_constraints) · [SQLite date.c](https://github.com/sqlite/sqlite/blob/master/src/date.c)。
