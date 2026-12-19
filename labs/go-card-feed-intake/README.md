# Go 卡价数据入口：报价不自动当成交，空美元价不当零

**解决什么业务问题？** 一条行情同时给出两种状态或两个价格，直接解析可能把挂牌算成成交，甚至用后面的低价覆盖原价。字符串金额、美元缺价和无时区日期也会影响同评级涨跌榜。

**建议怎么使用？** 在 Go 拉取端先检查 HTTP 完整性，再按原始 JSON 校验每一页。已知字段重复就拒绝整页。只有上游契约明确成交状态、实际成交时间含义和时区，才允许把 `SALE` 交给后续处理。挂牌独立，未知状态和时点保留待确认。

```sh
cd labs/go-card-feed-intake
GOTOOLCHAIN=local GOPROXY=off go test -v -count=1 ./...
```

最低 Go 1.23（`go.mod`），只使用标准库；测试真正起回环 HTTP。运行不需要凭据、数据库或市场接口。

1. [Fetch](feed.go) 用明确配置的可信 URL，给 HTTP 客户端配置超时与重定向约束。先检查 HTTP 200 再有界完整读取，返回结构错误不在日志打印来源原文。本例整个小页面超限失败；大页分批或流式时仍需先暂存，再按完整批次提交。
2. 把 JSON 边界 DTO 与业务结构分开。明确字段名和类型，不要假定字段名会自动忽略下划线。固定四位的正值或零不经过浮点，`1.2345 → 12345`（万分单位）。美元缺字段、null、真实零分别保留；USD 不是主金额，也不拿来自动换汇或排序。非法金额、溢出、同页重复 ID 都拒绝整页，这不是跨页去重或补录规则。
3. 只在可信的版本化合同中配置状态和时区。来源时间没时区且生产者语义未证实，不用运行机器时区；即使有时区，也不能把挂牌时间当成交。同样不要用形似纪元的 `LastOnTime` 填补不能核实的 `EffectiveDate`。下游只有 `SALE` 输出能进入标准成交事实，尚须关联可信卡片/评级、市场、币种与成交 ID。已有可信成交可直接运行 [MySQL 同评级排名](../mysql-card-grade-return/README.md)。输入有重叠页时，见[跨页冲突与重试](../../docs/scenarios/card-grade-return.md#page-replay)。
4. 真实系统应保留来源/解析版本及批次标记，重投按稳定成交键关联，待核对不作为 0 写入看板。记录 HTTP 错误与 JSON 解析错误为两种问题，不因用户复制出来的文本不完整推断压缩、分块或平台故障。

<a id="duplicate-fields"></a>
## 同一条行情里有两个状态，应该取哪一个？

本例不猜字段优先级。在 `Fetch` 收到最多 64 KiB 的响应后，直接把原始字节交给 [`Decode` 和 `decodeObject`](feed.go)。一旦上游中间层已把对象转成普通 map 再序列化，丢失的第一次赋值就无法在这里还原。

- 用 `json.Decoder.Token` 依次读取解转义后的键。顶层检查 `Items`，每行独立检查 `ID`、`Price`、`USD_Price`、`Status`、`EffectiveDate` 和 `LastOnTime`。沿用单次大小写兼容，用 `strings.EqualFold` 匹配。第二次绑定同一字段即报错，即使取值相同或第一次为 null。
- 不同记录可以有相同字段名。同页两条记录的成交 ID 相同仍由原来的行间检查拒绝。`USDPrice` 不等同于 `USD_Price`。无关扩展按完整 JSON 值跳过，扩展内部不做业务字段判重。
- `{"Items":[]}` 是有效空页。缺少数组、数组为 null、行格式错误或已知字段重复时，返回 `nil` 和错误，前面的好行也不交付。错误中的行号从 0 开始。接入方应保留上个成功进度，记录批次和出错字段，等来源更正再取这一页。并发采集、持久化去重和已发布榜单的纠正需要另外处理。

### 2026-12-14 复现与修复验证

macOS 26.5 arm64，Go 1.24.2，真实 `httptest` 回环 HTTP 服务，状态含义由测试约定。修复前，原有两项测试通过，但以下[新增对照](feed_test.go)中 12 个异常页面全被接受。修复后 12 个页面都返回错误和零条记录。

| 合成 HTTP 200 数据 | 旧入口 | 修复后 |
| --- | --- | --- |
| 第一条有效，第二条含 `"Status":200,"status":100` | 第二条从挂牌变成交 | 整页拒绝，报 `row 1: duplicate Status in feed JSON` |
| 同一成交先写 `"Price":"500.00"`，又写 `"Price":"1.00"` | 只剩 1.00，万分单位为 10000 | 拒绝重复 Price |
| 有成交的 `Items` 后跟 `"items":[]` | 返回成功空页 | 拒绝重复 Items |
| 重复拉取冲突页两次，再拉取更正页两次 | — | 前两次无输出。更正后同一成交 1.2345、挂牌 500.00，两次结果一致 |

运行上方测试，核对 `TestFeedFieldConflicts` 的 12 个子用例、`TestEmptyPageIsNotAnInvalidPage` 和 `TestCorrectedFeedReplay`。后者打印以下结果，金额以万分单位表示。

```text
two rejected pages: no rows; corrected replay: SALE=12345 LISTING=5000000, null and zero USD distinct
```

同目录运行 `GOTOOLCHAIN=local GOPROXY=off go test -race -v -count=1 ./...` 也通过。这次仅验证本地输入分类与重复读取，未测数据库幂等写入。参考 [RFC 8259 对对象成员名的约定](https://www.rfc-editor.org/rfc/rfc8259.html#section-4)、[Go 1.24.2 的键匹配实现](https://github.com/golang/go/blob/go1.24.2/src/encoding/json/decode.go)和 [Decoder.Token 示例](https://pkg.go.dev/encoding/json@go1.24.2#example-Decoder.Token)。

### 原始金额和时间验证

**2026-12-12 实测**　OpenAI 托管 Debian 13 x86_64、Go **1.27.5** 官方发行，实际 `net/http` 与 `encoding/json`。样本四行仅一条成为 SALE：`1.2345 = 12345`，样本契约 UTC+08 的 12 月 12 日零点为前一日 16:00 UTC。挂牌 0 不入、未经核实的 `-2` 不入、无效时间不入；时区未知或日期不代表成交也不入。分别检查 null、0 和缺失；HTTP 503、短传输、截断 JSON、尾部多一份 JSON 或过大无输出；金额类型、分位溢出或重复行使整页返回错误。

状态码和时区都是**合成契约**，不定义真实平台状态、价格口径、成交时间、翻页一致性或当前接口。没有验证实际 Go→MySQL、数据库事务、压缩或断点恢复。[Go JSON](https://pkg.go.dev/encoding/json#Unmarshal) · [时间解析](https://pkg.go.dev/time#ParseInLocation) · [HTTP Do](https://pkg.go.dev/net/http#Client.Do)。

### 2026-12-15 从 Go 校验到 MySQL 同评级排行

从仓库根运行 `sh labs/mysql-card-grade-return/verify.sh --feed`。[Go 读取命令](cmd/grade-page/main.go)仅从回环端口拉取合成页。经 PyMySQL 将事件回执、成交与进度一起提交。跨页同号改价或改变分类会拒绝整页，已提交末页的等价重试只核对原结果。见[运行条件与联调证据](../mysql-card-grade-return/README.md#page-replay)。仅适用于来源事件号不可变的合成契约。

[返回同评级涨跌场景](../../docs/scenarios/card-grade-return.md#intake-contract)

<a id="paid-freight"></a>

## 卡价有两份运费，到手价取哪一份？

**解决什么问题？** 同一张卡商品成交价 125.00，行情返回两个运费字段，分别显示 0.00 和 9.90。没有证据说明买家付的是哪个值，不能得出“免邮”，也不能任选一个加到成交价。挂牌更不是成交。

**怎么使用？** 采集时用 `encoding/json` 保留 `PostageMoney` 和 `NewPostageMoney` 原始 JSON 值（缺失、null、字符串零不同），不设优先级，只进待对账区。请先确认商品成交价不含运费。再从独立、已核验的最终买家账单按市场及成交 ID 关联同币种的实付运费；必须是能归到这笔成交的金额。只有证明是已成交且取到这条账单，才调用 [DeliveredTotal](delivered.go)。示例口径为商品成交价＋实付运费，不含税和其他费用，不改已有的商品成交价排行。

1. 无额外依赖，Go 1.23+。先调用 `Fetch(ctx, client, url, verifiedContract)` 读完整页，可信来源契约明确成交状态及时间。两个候选键重复绑定仍拒绝整页，不推进成功进度。
2. `DeliveredTotal(row, "CNY", nil)` 返回未知；只有真正核对到免邮凭证，才传 `PaidFreight{SaleID: row.ID, Currency: "CNY", Units4: 0}`。运费 8.50 传 85000，函数返回 1335000（133.50）。上游保证账单与同一市场、成交、口径匹配；不能自行拼造凭证。如果只拿到合并结算的总运费、没有独立分摊证据，先保留未知。
3. 下游把“商品成交价”与“含运费到手价”分字段，对未知使用 NULL 或单独状态，不混入同一个口径。错成交号、错币种、负值与溢出报错待核对，不静默发布；本例未实现数据库保存或账单更正流程。

```sh
cd labs/go-card-feed-intake
GOTOOLCHAIN=local GOPROXY=off go test -v -count=1 ./...
GOTOOLCHAIN=local GOPROXY=off go test -race -count=1 ./...
```

2026-12-19 09:00（北京时间），OpenAI 托管 Debian 13 x86_64、Go 1.27.5，使用真实回环 HTTP 的合成页面。两条商品成交价均 125.00；候选字段 0 与 9.90 不产生总价。最终实付运费 8.50 得 133.50，真实零得 125.00；挂牌不产出总价。重复运费字段拒绝整页。详见[回环和金额测试](delivered_test.go)。未接真实市场、未确认平台字段含义、账单来源、合并运费分摊或真实写库。

参考 [Go JSON RawMessage 文档与示例](https://pkg.go.dev/encoding/json#RawMessage)、[Go 1.27.5 解码器源码](https://github.com/golang/go/blob/go1.27.5/src/encoding/json/stream.go)。
