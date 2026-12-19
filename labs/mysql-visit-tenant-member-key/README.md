# MySQL 多店首页 UV：会员编号只在店内唯一

## 这个组件在项目中解决什么问题

跨店统计首页访问，店 1 的会员 23 和店 2 的会员 23 不是同一个业务身份。店 12 会员 3 拼成无分隔字符串，又会与店 1 会员 23 同为 `123`。另外，有些访问已登录却缺店号或会员号，不能改算未登录。MySQL 直接统计完整的「店＋会员」组合，并单列身份不全的登录访问。

## 怎么使用

1. 准备 MySQL 8.0。这里的登录人数定义成「去重后的店铺会员」，不是跨店自然人。若多个店真正共享账号，用已核对的统一会员键，别用这套店内口径代替。服务端取已确认登录状态；不要用会员号缺失来反推没登录。
2. 把 [report.sql](report.sql) 接入同一页面与 UTC 半开区间，统计总 PV、未登录 PV、登录 PV、登录身份不全 PV 和已识别登录 UV。MySQL `COUNT(DISTINCT 字段1, 字段2)` 去重组合，其中任意字段为 NULL 的记录不参与。SQL 用驱动参数传页面和日期范围，不把每日 UV 相加。
3. 展示正常的登录/未登录次数；身份缺失时将 3 标明为「已识别登录会员」，不可直接说登录总人数只有 3。源批次覆盖另行核对；没有收到事件不等于零。若要钻取，使用同一时间范围和两个身份字段列明细。

最小调用：

```sql
SELECT COUNT(DISTINCT shop_id, member_id)
FROM visit_event
WHERE signed_in = 1 AND page_code = 'home'
  AND happened_utc >= '2026-12-18 16:00:00'
  AND happened_utc <  '2026-12-20 16:00:00';
```

## 怎么核对结果

非 root Linux x86_64，准备 Python 3、pip、curl、dpkg-deb 和下载网络。脚本启动隔离的 MySQL 并自动清理。

```sh
sh labs/mysql-visit-tenant-member-key/verify.sh
```

Debian 13 x86_64、MySQL 8.0.46、PyMySQL 1.1.2 实测：北京时间两天首页共 8 次，其中未登录 2 次、登录 6 次，登录里 2 次缺完整身份。完整组合得到 3 个去重会员；两天分别 2+2 不能相加，裸会员号或直接拼接都误得 2。另一页面及恰在结束边界的访问不会混入。

只验合成数据与 MySQL 单节点查询，不改 Quick BI、不接真实事件或身份映射，不证明线上覆盖率和查询性能。

[MySQL 聚合函数官方文档](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html#function_count-distinct) · [MySQL 上游 COUNT DISTINCT 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/count_distinct.test)
