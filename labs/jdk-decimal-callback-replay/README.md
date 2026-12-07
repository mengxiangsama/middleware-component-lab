# JDK BigDecimal：付款回调重投时比较金额，不比较小数位写法

**解决什么问题**：同一支付事件第一次报 `19.9`，重发时报 `19.9000`。原样调用 `BigDecimal.equals` 会误认为金额有变化。反过来，若把 `19.901` 自动舍入成 `19.90`，又可能把异常输入当重投。

**怎么使用**：本例固定为以元表示的 CNY 回调。通过约定格式的字符串构造 `BigDecimal`，用 `setScale(2, RoundingMode.UNNECESSARY)` 精确规范到分。先按支付方与事件 ID 定位记录，再比较订单 ID 和规范化金额。运行需要 JDK 21，无额外依赖：

```bash
java labs/jdk-decimal-callback-replay/Verify.java
```

## 接入回调处理

1. 先独立做渠道验签、订单匹配和币种校验。回调金额按协议处理，不从 `double` 构造金额，不把币种默认为 CNY。不同币种、单位或允许的精度应按接口合同定义。
2. 同一事件且同一订单，如 `19.9`、`19.9000` 归一后同为 `19.90`，返回既有处理结果，不再记账。同一事件却变成另一订单或 `19.91`，保留旧记录并送核查。没有规范到分前，`compareTo` 可做纯数值比较，但不能代替精度校验。
3. 使用数据库唯一约束、事务或可靠幂等机制把受理记录和业务落账连在一起。不要用金额做幂等键，也不要把本实验的单进程 Map 当生产账本。付款方、商户账户等维度是否进入幂等键以渠道 ID 的唯一范围为准。

## 验证

真实 JDK 对比原始数值的 `equals=false` 与 `compareTo=0`，然后按两位精度验证重投、冲突和非法金额。另一支付事件使用相同金额仍可受理，两个渠道使用同名事件也互不覆盖。最后只有 3 条记录、金额合计 `59.70`，旧记录没有被冲突请求改掉。示例只用合成回调和单线程内存，不涉及真实支付、数据库或并发。

[JDK BigDecimal](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html) · [RoundingMode](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/RoundingMode.html)
