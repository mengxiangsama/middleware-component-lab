# RoaringBitmap 计算优惠券活动的发放人群

回访用户活动只给符合条件且已同意接收活动的会员发券。退款用户、测试账号和人工排除名单需要剔除。将各来源的用户编号放入 Java RoaringBitmap，可以批量计算交集和差集，得到该时点的候选名单和人数。真正发券前，按[回流资格复核](#targeted-audience)处理名单导出后的变化。

| 输入或组件 | 在项目中的分工 |
| --- | --- |
| 回访名单与同意名单 | 提供同一活动和统计时点的两组候选人。 |
| 退款、测试、人工排除名单 | 提供本次发券需要剔除的会员。 |
| Java RoaringBitmap | 对重复编号去重，计算名单交集、并集、差集和成员判定，也可将快照保存为可移植字节格式。 |

## 接入步骤

1. 给会员原始主键分配稳定且唯一的整数编号，保留反向映射。各名单使用同一映射。本实验采用非负 Java `int` 作为位图编号，长整型、雪花 ID 或字符串主键可通过持久映射表分配紧凑的递增编号。[RoaringBitmap Java 项目](https://github.com/RoaringBitmap/RoaringBitmap/tree/1.6.29)
2. 引入 `org.roaringbitmap:RoaringBitmap:1.6.29`，用 `bitmapOf` 或 `add` 收录候选和排除名单。重复编号只占一个集合成员。[实验 POM](pom.xml)
3. 先求符合条件与同意名单的交集，然后减去所有排除名单的并集。用 `contains` 核对单人是否符合条件，用 `getLongCardinality()` 读取人数。发券任务根据反向映射取得业务会员 ID，持久记录活动和会员的发放幂等键，例如对 `(campaign_id, member_id)` 设置唯一约束。

```java
var intersection = RoaringBitmap.and(returning, consent);
var excluded = RoaringBitmap.or(refunded, testUsers);
excluded.or(manuallyExcluded);
var audience = RoaringBitmap.andNot(intersection, excluded);
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。从仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/roaring-bitmap-coupon-audience/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 RoaringBitmap 1.6.29 上实测，1 项测试通过。测试逐项比较交集、排除名单及最终名单。从最终名单序列化出 48 字节，再在新的位图上反序列化，每个编号和人数都保持一致。[测试代码](src/test/java/io/github/middlewarelab/roaringaudience/CouponAudienceTest.java)

| 阶段 | 实测结果 |
| --- | --- |
| 回访用户及同意用户去重 | 回访 10 条变为 8 人，同意 9 条变为 8 人。 |
| 回访与同意取交集 | 7 人，未同意的 22 和仅出现在同意名单里的 2000003 均未进入交集。 |
| 排除退款、测试和人工名单 | 分别移除 18、65538、700001。 |
| 最终名单和字节往返 | 4 人，编号为 12、65537、131074、1500000001。 |

## 官方资料

- [RoaringBitmap 1.6.29 发行版](https://github.com/RoaringBitmap/RoaringBitmap/releases/tag/1.6.29) · [Java API 实现](https://github.com/RoaringBitmap/RoaringBitmap/blob/1.6.29/roaringbitmap/src/main/java/org/roaringbitmap/RoaringBitmap.java)
- [Roaring 可移植序列化格式](https://github.com/RoaringBitmap/RoaringFormatSpec)

<a id="targeted-audience"></a>
## 会员号超过 32 位，如何筛选回流发券名单？

**解决什么问题？** 12 与退款账号 4294967308 的低 32 位相同，截断会误删合法会员。上面的 32 位例子适合已有稳定映射的场合。

**建议怎么使用？** 直接使用 MySQL 无符号大整数时，按租户和活动分别调用 [ReturnAudience](src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java)。每行按制表符传十进制正整数和五个 0/1 标志，依次为回流、同意、退款、测试、屏蔽。用 [Roaring64NavigableMap](https://github.com/RoaringBitmap/RoaringBitmap/blob/1.6.29/roaringbitmap/src/main/java/org/roaringbitmap/longlong/Roaring64NavigableMap.java) 无符号排序，取前两组交集，再剔除后三组。重复会员或非法行让整批失败。候选不代表发券成功，落库前仍要检查撤回。

在仓库根运行 `./mvnw -B -ntp -f labs/roaring-bitmap-coupon-audience/pom.xml clean test`。2026-12-18 在 macOS arm64、JDK 21.0.5、Maven 3.9.11、RoaringBitmap 1.6.29 上 3 个测试通过，含[无符号边界与错误输入](src/test/java/io/github/middlewarelab/roaringaudience/ReturnAudienceTest.java)。[回流发券场景](../../docs/scenarios/coupon-claim-quota.md#targeted-audience)和[真库联调记录](../mysql-coupon-claim-quota/README.md#targeted-audience)另验两种撤回顺序。没有验证海量数据下的内存和速度。
