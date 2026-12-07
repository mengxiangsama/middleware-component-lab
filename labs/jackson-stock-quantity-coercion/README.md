# Jackson 3：库存快照只接受 JSON 整数件数

**解决什么问题：**绝对库存快照里的 `units` 必须是 JSON 整数。默认绑定可能把 3.75 截成 3，也可能把字符串 "5" 转成 5。坏快照应该保留当前库存；业务上明确发来的整数 0 则应正常表示售罄。

**怎么使用：**为库存事件单独建 mapper，禁用浮点转整数和标量放宽，启用必填和非空的 creator 检查。绑定成功后再检查 SKU 与非负数量，最后才替换已确认状态；不要把“解析成功”当成业务校验通过。

1. 准备 JDK 21 和 curl，从仓库根执行 `sh labs/jackson-stock-quantity-coercion/verify.sh`。脚本临时下载 Jackson Databind/Core 3.3.0 和 Annotations 2.23。
2. [Verify.java](Verify.java) 用 Java record 绑定同一 SKU 快照。反例默认把 3.75 读成 3，把 "5" 读成 5。严格入口分开拒绝这两笔，以及缺失、null、超出 int 范围和负数，均保留旧 7 件。
3. 通过的文本 SKU `000021` 和整数 `0` 更新成功：缺字段不当成 0。若别的接口确实接受数字字符串，不要直接改全局 mapper。消息大小、重复键、幂等和版本冲突需要各自单独设定。

Debian 13 / OpenJDK 21.0.13.1 / Jackson 3.3.0；仅 JVM 内合成库存摄入，不测试 Broker、旧 Jackson 版本、并发或数据库。

[Databind 3.x 反序列化选项](https://github.com/FasterXML/jackson-databind/blob/3.x/src/main/java/tools/jackson/databind/DeserializationFeature.java) · [Databind 3.x MapperFeature](https://github.com/FasterXML/jackson-databind/blob/3.x/src/main/java/tools/jackson/databind/MapperFeature.java)
