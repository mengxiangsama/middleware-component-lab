# Node.js JSON：保住 Java 传来的 64 位订单号

## 这个组件在项目中解决什么问题

Java 发货接口把数据库 `BIGINT` 订单号直接输出成 JSON 数字。管理端的 Node.js 把结果按订单号建索引时，`9007199254740992` 与 `9007199254740993` 会落到同一个 JavaScript `Number`，第二条会覆盖第一条。本例的预期是三条订单（含 `Long.MAX_VALUE`）都能精确查到，正常的件数仍是数字。

## 怎么使用

1. 推荐设计：Java 将订单号用 `Long.toString(orderId)` 放入 **字符串类型 DTO 字段**，JSON 输出 `"orderId":"9007199254740993"`。Node.js 按字符串做索引、输出和回传；校验必须是十进制正值且符合当前的 Java 有符号 64 位契约。如果某个业务编号允许前导零，保留原字符串，另写该编号的规则。
2. 迁移期：若只读旧接口且确认运行时支持 `JSON.parse` reviver 的 `context.source`，在解析原始 JSON 时只处理明确约定的订单 ID，用原始十进制文本恢复。环境不支持时直接拒绝此迁移路径，不用 `BigInt(value)` 补救：拿到舍入后的数字时原来的末位已经丢了。生产适配器应先确认字段路径或消息类型，避免同名字段混用。
3. 修改现网字段类型会影响旧消费者。先核对 OpenAPI/客户端、用版本化接口或字符串新字段逐步迁移；不要静默把旧契约从数字改成字符串。要计算时可单独用 BigInt，不要直接把 BigInt 交给普通 `JSON.stringify`。

从仓库根目录执行，需要 JDK（可用源码启动方式）和支持上述 reviver 源文本的 Node.js。实验的 Java 只生成固定、可信的数字样本，应用实际序列化应使用原有 JSON 库。

```sh
node --test labs/node-json-java-order-id/verify.mjs
```

| 输入和处理方式 | 实测 |
| --- | --- |
| Java 数字 JSON，Node.js 普通解析 | 三条只剩两个索引键；第一对相邻订单合并 |
| 同样数字 JSON，按原始十进制文本适配 | 三条订单都保留，指数写法和超界值拒绝 |
| Java 直接输出字符串订单号 | 三条都保留，经过 JSON 往返仍不变 |

2026-12-04 原版实测：Debian 13 x86_64、OpenJDK 21.0.13.1、Node.js 24.22.3，两项测试。进程通过真实 JSON 字节交接，不连接数据库、HTTP 或浏览器。此例验证的是新旧编码行为，不表示生产系统已经错配。

参考：[ECMAScript JSON.parse 规范](https://tc39.es/ecma262/multipage/structured-data.html#sec-json.parse) · [TC39 源文本示例](https://github.com/tc39/proposal-json-parse-with-source) · [Java Long API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Long.html)

<a id="order-id-pages"></a>
## 发货列表重复拉页后，能用最后一条覆盖前面的件数吗？

[发货列表](../../docs/scenarios/shipment-header-pagination.md#order-id-pages)按固定快照、每单一个正整数总件数读取时，应拒绝同号不同量。旧版直接构造 Map，第一单件数从 1 变为 9 也会被接受。先明确上游提供的是汇总行，单个 JSON 对象不能含重复字段名。

[Java 生产端](Orders.java)优先选 v2。Node 在获取原始响应后、推进分页游标之前调用[合并模块](orders.mjs)：

~~~js
import { mergePage, legacyReviver } from './orders.mjs';

let index = new Map();
function acceptPage(raw, legacy = false) {
  const rows = JSON.parse(raw, legacy ? legacyReviver : undefined);
  index = mergePage(index, rows);
}
~~~

按页串行处理，成功才推进游标。重复同量不累加。缺少编号、编号不合契约、件数非法或同号异量会抛错，临时副本丢弃。保留上次成功位置，核对数据后重拉。快照已变则从新快照重新建表。每页复制已有索引，适合可放入内存的小清单。多写者、持久化游标和大批量导入需要额外的事务控制。

2026-12-28，macOS 26.5 arm64、Corretto 21.0.5、Node.js 22.16.0。按上方命令运行[联测](verify.mjs)三次，每次均输出 `# pass 4`、`# fail 0`。Java 子进程实际输出新旧两种 JSON。第一页两单分别为 1 和 2 件，重拉不增加。下一页先出现第三单，随后遇到冲突或坏行，原索引仍只有两单。改正后按顺序得到 1、2、3 件。未连接真实 HTTP、数据库、浏览器，未验证跨进程发布。

[V8 源文本测试](https://raw.githubusercontent.com/nodejs/node/v22.16.0/deps/v8/test/mjsunit/harmony/json-parse-with-source.js) · [JDK Long 源码](https://raw.githubusercontent.com/openjdk/jdk21u/master/src/java.base/share/classes/java/lang/Long.java) · [Node 测试命令](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/test.md)
