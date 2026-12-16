# MySQL 同款不同规格共享每日限购

**解决什么？** 同款衣服红色、蓝色各有库存。政策是每人每天最多买同款 2 件，而不是每种颜色 2 件。购物车里红 1＋蓝 2 应整单拒绝；分两次并发下单也不能买到 3 件。

**怎么用？** MySQL/InnoDB 中按 SKU 归并购物车行，再用服务端可信的 SKU → SPU 归属把同款数量求和。按「买家＋SPU＋业务日」条件占额度，按 SKU 条件扣库存，与订单一起提交。仅每单限制、不累计历史时，校验购物车内 SPU 合计即可，不需要每日用量表；按 SKU 限购则应保留 SKU 键，见[每日限购与跨天取消](../mysql-daily-purchase-limit/README.md)。

## 接到结算提交

1. 取已认证买家、服务端时间和购物车快照；校验数量，合并重复 SKU，解析可信 SPU 归属。示例固定北京时间日界、上限 2，SKU → SPU 在实验中不可变。
2. 插入买家＋请求键订单；同键同数量清单读原业务日及订单，同键改清单返回冲突。上面按 SKU 排序，重排或拆分同 SKU 的行不改变请求身份。若需拒绝也有稳定回执，应另存业务拒绝，本例不存。
3. 用 [DDL](schema.sql) 的唯一桶键为每个 SPU 初始化 0（已存在不重置），以 SPU 升序执行：
   ```sql
   UPDATE spu_usage SET used = used + ?
   WHERE buyer = ? AND spu = ? AND biz_day = ? AND used + ? <= ?;
   ```
   第一个和倒数第二个参数是该 SPU 本单合计，最后一个是服务端规则上限。更新不等于 1 行就回滚。再按 SKU 升序条件扣库存；任一行失败都回滚前面所有占用和订单。所有会修改这些行的入口应采用相同层次与顺序，事务内不请求外部服务。生产若可改 SPU 归属，要锁定并重验或按版本校验；服务端也应限制行数和数量。
4. 若规则变更但当天用量继续累计，不可把版本放进桶键导致用量清零。若业务明确换活动或换统计窗口才建立新桶；新旧规则切换时的并发裁决、取消返还和支付口径需另验。

## 运行与核对

```sh
sh labs/mysql-spu-daily-limit/verify.sh
```

非 root Linux x86_64、Python 3.9+（含 zoneinfo/系统时区）、pip、curl、dpkg-deb。脚本使用固定 MySQL 8.0.46、PyMySQL 1.1.2 和 libaio，启动一次性回环 TLS 库，退出清理，不需要 Docker。应用可用现有 MySQL 驱动。

| 2026-12-16 云端业务断言（CPython 3.12.16） | 结果 |
| --- | --- |
| 同一购物车红 1＋蓝 2 | 超过共享上限 2；不留订单或用量、不扣库存 |
| 两连接不同请求键，红 2 和蓝 1 | B 确实在 `data_lock_waits` 等 A 的 SPU 桶，两连接 ID 一一核对；A 成功、B 限购；红 5→3，蓝仍 6 |
| 凌晨同键重试／改规格 | 同内容回昨天；改单冲突，不占新日额度 |
| 新订单占两个 SPU 后第二个 SKU 缺货 | 两个额度、已扣的第一个 SKU 和订单全部回滚；当天全有货的新单再成功 |

[启动脚本](verify.sh) · [事务及实测断言](verify_spu.py) · [MySQL DML 上锁范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html) · [8.0.46 官方 InnoDB 插入源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)。仅合成累计政策和真实单库，不表示实际项目的 `buy_max` 是累计规则。未验证改版、取消、支付、HTTP、Spring 或压测。
