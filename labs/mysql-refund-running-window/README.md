# MySQL 退款流水：同毫秒退款逐笔累计，翻页也保留前缀

## 这个组件在项目中解决什么问题

一笔付款 ¥99.99，先退 ¥10.00；接着两个确认退款恰在同一毫秒，分别 ¥50.00 和 ¥39.99。对账页按条展示，累计应是 ¥10.00、¥60.00、¥99.99。只按时间做窗口排序时，MySQL 的默认范围会将同时间的两条提前一起算；如果先过滤下一页再做窗口，第二页则只显示这页的 ¥39.99。

## 怎么使用

1. MySQL 8.0。输入须是已经确认为成功、按稳定退款 ID 去重的付款流水。本例以「生效时间＋持久序号」定义回放顺序；如果业务按受理或账务记账顺序，应换用相应稳定顺序。序号不能来自当前页的自动编号。
2. 在 [report.sql](report.sql) 中用这两个字段排序、显式声明 `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`，按一笔付款的完整成功流计算。外层才用同样的顺序做游标过滤、排序和分页。目标消费"截至该笔已确认退了多少"，不要把这个余额拿来受理新退款：未知或处理中申请仍可能占预算。
3. 多页审计固定已发布账本版本或一致读，防止后来补录改变前面页的累计。本例没有并发或版本发布。要限制只显示某日期，也应在累计算完后裁剪显示范围，或另算一致的期初累计。

核心写法：

```sql
SUM(cents) OVER (
  ORDER BY effective_at, seq
  ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
)
```

## 怎么核对结果

非 root Linux x86_64、Python 3、pip、curl、dpkg-deb 和下载网络。

```sh
sh labs/mysql-refund-running-window/verify.sh
```

Debian 13、MySQL 8.0.46 / PyMySQL 1.1.2 隔离实测。默认按时间累计 1000/9999/9999 分；固定逐行窗口得到 1000/6000/9999 分。按第二条续页时返回第三条，保留先前 6000 分累计；错误地提早分页只得到 3999。另一笔付款和状态未知者不混入成功累计。未接真实退款、不验证写侧预算、并发翻页或实际 BI。

[MySQL 窗口帧官方文档](https://dev.mysql.com/doc/refman/8.0/en/window-functions-frames.html) · [MySQL 上游窗口测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/window_functions.test)
