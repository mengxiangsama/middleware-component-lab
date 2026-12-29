# Jackson 3：库存快照只接受 JSON 整数件数

**解决什么问题：**绝对库存快照里的 `units` 必须是 JSON 整数。默认绑定可能把 3.75 截成 3，也可能把字符串 "5" 转成 5。坏快照应该保留当前库存；业务上明确发来的整数 0 则应正常表示售罄。

**怎么使用：**为库存事件单独建 mapper，禁用浮点转整数和标量放宽，启用必填和非空的 creator 检查。绑定成功后再检查 SKU 与非负数量，最后才替换已确认状态；不要把“解析成功”当成业务校验通过。

1. 准备 JDK 21 和 curl，从仓库根执行 `sh labs/jackson-stock-quantity-coercion/verify.sh`。脚本临时下载 Jackson Databind/Core 3.3.0 和 Annotations 2.23。
2. [Verify.java](Verify.java) 用 Java record 绑定同一 SKU 快照。反例默认把 3.75 读成 3，把 "5" 读成 5。严格入口分开拒绝这两笔，以及缺失、null、超出 int 范围和负数，均保留旧 7 件。
3. 通过的文本 SKU `000021` 和整数 `0` 更新成功：缺字段不当成 0。若别的接口确实接受数字字符串，不要直接改全局 mapper。消息大小、幂等和版本冲突需要各自单独设定。

Debian 13 / OpenJDK 21.0.13.1 / Jackson 3.3.0；仅 JVM 内合成库存摄入，不测试 Broker、旧 Jackson 版本、并发或数据库。

[Databind 3.x 反序列化选项](https://github.com/FasterXML/jackson-databind/blob/3.x/src/main/java/tools/jackson/databind/DeserializationFeature.java) · [Databind 3.x MapperFeature](https://github.com/FasterXML/jackson-databind/blob/3.x/src/main/java/tools/jackson/databind/MapperFeature.java)

<a id="stock-json"></a>

## 同一快照有两个件数，为什么 7 件会突然变成售罄？

**建议在接收原始 JSON 时拒绝重复字段。** 例如 `{"units":7,"units":0,"sku":"000021"}` 中两个值都是合法整数，旧入口却读成 0。若重复的是货号，仅检查最后一个值还可能把别的货品清零。参见[库存展示方案](../../docs/scenarios/stock-display-out-of-order.md#stock-json)。

1. 在消费者把原文转换为对象之前，按 [Verify.java](Verify.java) 配置专用 mapper。启用 [STRICT_DUPLICATE_DETECTION](https://raw.githubusercontent.com/FasterXML/jackson-core/jackson-core-3.3.0/src/main/java/tools/jackson/core/StreamReadFeature.java)，同名字段即使同值也拒绝。检测需要跟踪字段名，避免给无关接口增加开销。[FAIL_ON_TRAILING_TOKENS](https://raw.githubusercontent.com/FasterXML/jackson-databind/jackson-databind-3.3.0/src/main/java/tools/jackson/databind/DeserializationFeature.java) 在这个版本默认开启，示例显式保留，防止单条消息夹带第二个对象。整条 `null` 单独拒绝。
2. 映射或业务校验失败时不覆盖旧库存。实际接入可隔离原消息并向权威源重新取数，不循环重试同一坏报文。合法重传还需核版本和幂等，不能用字段去重代替事件去重。
3. 从仓库根运行 [verify.sh](verify.sh)。使用页首依赖，核对下面的最后一行。另见 [Jackson 官方重复字段用例](https://raw.githubusercontent.com/FasterXML/jackson-core/jackson-core-3.3.0/src/test/java/tools/jackson/core/unittest/read/ParserDupHandlingTest.java)。

```sh
sh labs/jackson-stock-quantity-coercion/verify.sh
```

```text
strict mapping + domain guard rejects 12 invalid inputs, retains 7; integer 0 applied
```

2026-12-25，macOS 26.5 arm64、OpenJDK 25+36、Jackson Core 和 Databind 3.3.0、Annotations 2.23。旧入口实测重复数量和重复货号都能把 7 件改成 0，整条 null 抛空指针。修复后连续两次运行，原有六种坏输入及新增的数量重复（三种）、货号重复、双对象和整条 null 均被拒绝，每次仍为 7 件。随后合法整数 0 生效。仅验证 JVM 内快照更新，未验证隔离队列、权威回查或并发更新。

<a id="text-sku"></a>
## 数字货号 21 能更新文本货号 "21" 的库存吗？

当消息契约规定货号为文本时，拒收数字货号。若按绑定后的字符串比对，错误消息也可能把商品标成售罄。对确实允许数字编码的来源，另做明确的映射，不能凭数值猜回前导零。

在库存消费者的[专用 mapper](Verify.java) 上对 String.class 配置 withCoercionConfig，拒绝 Integer、Float 和 Boolean 三类输入。它影响此 mapper 的所有字符串字段，适合这个独立的库存快照类型。必须传入原始 JSON，不能先把字段转为字符串。通过后仍须核对目标 SKU、数量、版本和重复事件。拒收时保留旧展示并隔离原文，待上游更正后按版本重放。不要用旧展示直接承诺可售量。

从仓库根按页首依赖执行 [verify.sh](verify.sh)：

```sh
sh labs/jackson-stock-quantity-coercion/verify.sh
```

2026-12-30，macOS 26.5 arm64、Corretto 21.0.5、Jackson Core 和 Databind 3.3.0、Annotations 2.23。修复前向各自同名文本 SKU 发出 0 件快照，数字 21、浮点 21.5 和布尔 true 都把 7 件覆盖成 0。修复后两次运行均输出：

```text
SKU: 3 non-text rejected at 7; 3 matching strings applied at 0
```

每个反例只把货号加上引号就可更新到 0，原 12 个坏输入仍拒收。仅验证 JVM 内绑定和替换，未验隔离队列和并发版本控制。[输入类型](https://javadoc.io/static/tools.jackson.core/jackson-databind/3.3.0/tools.jackson.databind/tools/jackson/databind/cfg/CoercionInputShape.html) · [官方转换用例](https://github.com/FasterXML/jackson-databind/blob/jackson-databind-3.3.0/src/test/java/tools/jackson/databind/convert/CoerceMiscScalarsTest.java)
