# Java 21：列表显示价与排序价用同一个结果

在箱子列表中，公开活动人人可见，私有优惠只用于当次认证会员的列表。不要用 `BigDecimal.ZERO` 代替没查到券：它不是空值。

## 运行

仅需 JDK 21，无构建配置或外部依赖。仓库根执行：

```sh
java labs/jdk-box-list-pricing/BoxListPricing.java
```

2026-12-13，北京时间；OpenAI 托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1，合成目录 4 行、优惠策略口为内存 fixture。实际输出：

```text
old guest: display=0 sort=10.50
guest=10.50 [21, 31, 11, 41], member=9.00 [11, 21, 31, 41], free=0.00 [11, 21, 31, 41]
PASS no-coupon, login/logout, stable ties and invalid/failing quote
```

11 号原价 ¥15、公开活动 ¥10.50，21、31 号无公开活动均为 ¥10，41 号虽 ¥1 但即将开放，在可售段后。数组是按响应顺序的箱子 ID。程序断言响应映射前的原价、公开价、当前有效价、展示字符串、来源和整页顺序；倒转输入还按 ID 稳定排序。会员券比公开价贵、恰好相等、没有适用券均返回公开价，允许的真零不会被抹掉；读取失败、负值和多于两位有效小数均不伪报无券。登录、换会员、退出复用同一份不可变目录；游客不触发会员券查询。

用 `BigDecimal` 从十进制文本读取，`compareTo` 按数值比较、价格规范为两位小数；不同状态、同价时由独立排序键决定。生产若已有明确舍入规则，在报价服务统一执行，不能在列表偷偷改变。

未验证真实 HTTP、JSON 或浏览器、客户端缓存/CDN、数据库分页、实际活动/券资格、库存或支付；断言只是列表服务产出的值和顺序。[场景与选择](../../docs/scenarios/box-list-price-view.md) · [Oracle BigDecimal](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html) · [Oracle Comparator](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Comparator.html) · [OpenJDK 21u 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/math/BigDecimal.java)
