# RoaringBitmap 计算优惠券活动的发放人群

回访用户活动只给符合条件且已同意接收活动的会员发券。退款用户、测试账号和人工排除名单需要剔除。将各来源的用户编号放入 Java RoaringBitmap，可以批量计算交集和差集，得到该时点的候选名单和人数。需核对被排除会员的资格变化时，查[冻结明细](#frozen)。真正发券前，按[回流资格复核](#targeted-audience)处理名单导出后的变化。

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

<a id="approved-members"></a>
## 批准发给两人，导出也是两人，怎么发现换了会员？

若已有独立批准的最终名单，给 [ReturnAudience](src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java) 传 `--approved FILE`。标准输入仍是上方六列数据。批准文件每行一个无前导零的正整数会员号，不能由待验文件反推。调用方先确认租户、活动、批次和文件完整性。程序只比较集合，双方都空会通过，不能用空文件证明审批已完成。

先拒绝重复批准号，逐个确认批准会员都在候选位图里，再比较两边基数。这样能发现整行丢失和额外候选，代价是多维护一份位图。无参数模式仍只做资格筛选。下游先暂存输出，进程成功退出再交付，失败时丢弃临时结果并排查。重复计算不会发券，[发券端](../../docs/scenarios/coupon-claim-quota.md#targeted-audience)另做幂等和撤回复核。

在仓库根用 JDK 17+、curl 与 POSIX shell 执行。测试两份人数都为 2 的输入。

```sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  curl -fsSL https://repo.maven.apache.org/maven2/org/roaringbitmap/RoaringBitmap/1.6.29/RoaringBitmap-1.6.29.jar -o "$tmp/bitmap.jar"
  src=labs/roaring-bitmap-coupon-audience/src/main/java/io/github/middlewarelab/roaringaudience
  javac --release 17 -cp "$tmp/bitmap.jar" -d "$tmp" "$src/ReturnAudience.java"
  select_members() {
    java -cp "$tmp:$tmp/bitmap.jar" io.github.middlewarelab.roaringaudience.ReturnAudience --approved "$tmp/approved"
  }
  printf '18446744073709551615\n12\n' > "$tmp/approved"
  printf '12\t1\t1\t0\t0\t0\n4294967308\t1\t1\t0\t0\t0\n' > "$tmp/rows"
  if select_members < "$tmp/rows" > "$tmp/out" 2> "$tmp/error"; then exit 1; fi
  grep -q 'missing approved member' "$tmp/error"
  test ! -s "$tmp/out"
  echo 'same count, wrong member: rejected before output'
  printf '18446744073709551615\t1\t1\t0\t0\t0\n12\t1\t1\t0\t0\t0\n' > "$tmp/rows"
  select_members < "$tmp/rows" > "$tmp/out"
  printf '12\n18446744073709551615\n' > "$tmp/expected"
  cmp "$tmp/expected" "$tmp/out"
  cat "$tmp/out"
)
```

2026-12-25，macOS 26.5 arm64、OpenJDK 25、RoaringBitmap 1.6.29，以上命令输出如下。

```text
same count, wrong member: rejected before output
12
18446744073709551615
```

用 javac --release 17 和 JUnit Platform Console 1.12.2 两次运行本模块全部 4 个测试通过。[核对断言](src/test/java/io/github/middlewarelab/roaringaudience/ReturnAudienceTest.java)覆盖漏行、多行、同数换人、批准号重复或格式错误、双方为空和换序重跑。未验证两份输入同时出错、资格标志变化但候选不变、外部审批和真实发券。

[上游说明](https://github.com/RoaringBitmap/RoaringBitmap/blob/1.6.29/README.md) · [上游测试](https://github.com/RoaringBitmap/RoaringBitmap/blob/1.6.29/roaringbitmap/src/test/java/org/roaringbitmap/longlong/TestRoaring64NavigableMap.java)

<a id="frozen"></a>
## 回流券名单未变，怎样发现排除原因或同意状态变了？

会员 4294967308 因退款被排除，后来同意标志从 1 变 0。两次名单都只有会员 12，仅核对批准号无法发现差异。需要复现审批依据时，在[圈人程序](src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java)中同时传入 `--approved` 和 `--frozen`。只关心最终人员集合时，原来的 `--approved` 即可。

1. 由上游独立冻结同租户、同活动、同一批次的全量资格明细及最终批准号。明细无表头，按制表符分隔会员号、回流、同意、退款、测试、屏蔽。输入快照采用相同格式，批准文件每行一个会员号。
2. 六个位图分别记录会员存在性和五个标志。先按会员核对，重复、缺失、多出或标志改变均阻断输出，再复用批准号核对。全零会员也要保留。额外内存随冻结明细增长，大名单先测容量。
3. 失败暂停该批次。若合法撤回造成差异，应保留撤回并重新审批，绝不能拿旧同意值覆盖当前授权。仅文件传输出错时可修复并重跑。示例用原文件作一致性对照，不代表恢复了授权。生产要固定不可变输入，输出写临时文件，成功后才发布。发券时另行检查当前资格和幂等键。

2026-12-29，macOS 26.5 arm64、OpenJDK 17.0.16、RoaringBitmap 1.6.29。仓库根执行，依赖未缓存时去掉 `-o`，自定义 Maven 本地库时同步调整 jar 路径。

```sh
./mvnw -o -B -ntp -f labs/roaring-bitmap-coupon-audience/pom.xml clean verify
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  lab=labs/roaring-bitmap-coupon-audience
  jar="$HOME/.m2/repository/org/roaringbitmap/RoaringBitmap/1.6.29/RoaringBitmap-1.6.29.jar"
  select_members() {
    java -cp "$lab/target/classes:$jar" io.github.middlewarelab.roaringaudience.ReturnAudience --approved "$tmp/approved" "$@"
  }
  printf '12\n' > "$tmp/approved"
  printf '12\t1\t1\t0\t0\t0\n4294967308\t1\t1\t1\t0\t0\n' > "$tmp/frozen"
  printf '12\t1\t1\t0\t0\t0\n4294967308\t1\t0\t1\t0\t0\n' > "$tmp/changed"
  select_members < "$tmp/changed"
  if select_members --frozen "$tmp/frozen" < "$tmp/changed" > "$tmp/out" 2>"$tmp/err"; then exit 1; fi
  grep -q 'qualification changed at column 3' "$tmp/err"
  test ! -s "$tmp/out"
  echo 'consent changed: rejected before output'
  select_members --frozen "$tmp/frozen" < "$tmp/frozen"
)
```

```text
12
consent changed: rejected before output
12
```

[模块测试](src/test/java/io/github/middlewarelab/roaringaudience/ReturnAudienceTest.java)两轮各 5 项通过，覆盖同意变化、退款换测试排除、全零行漏传、重复、多行、批准号不符及换序重跑。未验证上游冻结可信性、两份文件同时出错或真实发券。
