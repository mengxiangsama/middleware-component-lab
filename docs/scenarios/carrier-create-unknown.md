# 快递下单后没收到应答，能不能换单号重试？

**解决什么业务问题？** 发货 Worker 已提交创建运单请求，连接断开或超时。接手者不知道承运商是否已创建；换号重试可能重复开单，看到外层成功也不等于真的拿到运单；两个查询 Worker 得到同引用的不同运单时，不能都当作幂等接受。

**建议怎么用？** 每票固定一个承运引用，结果未知先查原单，不换号新建。同一销售单分仓、分票需要不同意图和不同引用。查单返回空或错误时仍按未知处理。若同一引用查到不同运单，先[保存回执并恢复未处理项](#receipt-inbox)，再按[冲突证据暂停核查](#conflict-review)。

| 做法 | 何时适用 | 验证范围 |
| --- | --- | --- |
| 先持久化意图，再按原引用查结果 | 渠道有查原单的接口；查到后核对身份、业务状态和运单类型 | [真实回环 HTTP 与 SQLite 联动](../../labs/python-carrier-create-unknown/README.md)，承运端是合成夹具 |
| UNKNOWN 到 CREATED 的数据库约束 | 要保留未核实状态；回执两列必须一起齐 | [SQLite 半空复合引用](#partial-carrier-reference)，只验证存储边界 |
| 同键重发创建请求 | 只有渠道现行协议明确幂等作用域、期限、返回语义，且参数完全一致才考虑；超期或冲突需核查 | 本轮未验证，不能默认顺丰或其他渠道支持 |
| [原文已保存，发送前强停](#saved-before-send) | 低并发复查，原物理流和主题不复用，允许抢位失败后暂停 | JetStream 按原计划条件发布。两个进程同时接手只写一条，SQLite 收件提交后才确认 |
| [发布确认丢失后补绑](#lost-puback) | JetStream 已收消息，发送前保存了原始发布计划，流身份固定 | 核实原位置、请求编号和字节后补绑。位置被抢或证据不全继续暂停 |
| [错票隔离](#wrong-ticket)后继续接收其他票 | 已用 JetStream 持久投递，可信发布绑定指向甲票，完整回执却写乙票的引用 | SQLite 提交原文后才能确认，甲票继续暂停。需要独立存储和人工核查 |
| [坏回执留证](#malformed-receipt) | 甲票缺主单或 JSON 解析失败，乙票可独立处理，能验证发布前原文与唯一归属 | 甲票隔离，乙票独立入箱。需要人工跟进，不自动解除暂停 |
| 暂停自动处理，转人工核查 | 渠道无法按原单查、长期不可见，或结果冲突 | 查不清仍为 UNKNOWN。已落库的冲突返回 REVIEW_REQUIRED，未实现人工裁决、告警或解除流程 |

## 接到业务的哪一步？

1. 发货意图建立时，把承运商、账号作用域、稳定引用和本票身份入库，先提交后发请求。若进程在提交后、发送前死掉，按未知恢复；除非有独立证据证明没下过单，不因一时查不到而再发。
2. 创建响应丢失、网关成功但业务失败，或者接管 Worker 发现未知，走查单通道。限定查单频率和总期限；生产中查询迟滞要按当前渠道合约处理。用原引用请求，不从缓存临时生成新号。
3. 查到时检查订单引用和业务响应；按运单类型分辨主单、子单与签回单，并保存结果。数据库只将该票从未知迁移到「运单已创建」。接着根据交接与平台回写各自的证据处理，不将这三个动作合并为一个「已发货」。

[顺丰丰桥官方规范（历史版）第 2.4 节](https://qiao.sf-express.com/doc/download/%E4%B8%B0%E6%A1%A5%E5%B9%B3%E5%8F%B0%E6%96%B0API%E6%8E%A5%E5%8F%A3%E8%A7%84%E8%8C%83.pdf#page=25)说明创建结果未返回时可按客户订单号查询；同文也有网关成功但业务重复号的示例。现行签约渠道的字段、权限、查询可见性和何时可安全补单须另核验。

## 最小命令和结果

```sh
python3 -B labs/python-carrier-create-unknown/verify.py
```

2026-12-08 自有云，CPython 3.12.16 + SQLite 3.53.1：合成承运端提交后断开，第一票创建 1 次、查询 3 次，前两次空／503 持续未知，第三次恢复原运单；第二票收到内层 `8016` 后查原号，创建请求和查询各 1 次。主单不在列表第一位也正确入库。未接真实顺丰、平台回写、外部交接、真实网络超时或数据库故障切换；故障注入是回环断开。任务领取及旧回执保护另见[发货任务超时重领](shipment-task-lease-recovery.md)，并未和那些中间件联调。未验证项目见[待办](backlog.md)。

## 同一个引用，查到两份不同运单怎么办？

接收位置见 [`accept()`](../../labs/python-carrier-create-unknown/verify.py)。原实现只检查数据库状态为 `WAYBILL_CREATED`，导致 A 已入账后，B 的不同运单也返回接受成功。现在条件更新后同时读取已存状态和运单快照；只有主单、子单、签回单三个分类的完整号码集合一致才返回 `True`。各分类内只排序，不改号码字符串，不把跨分类号码当作同一结果；整数/字符串运单类型沿用既有规范化。

2026-12-09，macOS 26.5 ARM64、CPython 3.13.7、SQLite 3.50.4，运行上面的同一命令。两个查询线程各自先用独立 SQLite 连接读到 UNKNOWN，并取得真实回环 HTTP 的同引用回执；Barrier 确认两份均到达后才允许写入，Event 确认 A 提交后才让 B 尝试。A 返回 True，冲突 B 返回 False，独立重读仍是 A 的完整分类快照。同集合乱序及类型整数/字符串变化可重放；主单、子单、签回单任一变号均拒绝且原值不变；旧版未排序快照也能重放且原始 JSON 不改。详见[例程输出与范围](../../labs/python-carrier-create-unknown/README.md)。

上述历史测试控制了回执提交顺序，没有测数据库锁等待或并发负载。系统只核对已经收到的回执，不会持续复查渠道是否后来改号。[SQLite 隔离](https://sqlite.org/isolation.html) · [条件 UPDATE](https://sqlite.org/lang_update.html)

<a id="intent-recovery"></a>

## 旧档覆盖了运单，恢复任务为什么又下了一次单？

**解决什么业务问题？** 承运方已回主单 A，收件箱也记了 A。只恢复业务表后，这票可能显示 B，甚至退回待创建。若只看业务状态，会放行错单、重发创建请求，或把后来的 B 也记成匹配。

**建议怎么使用？** 在发货 Worker 首次发送、接手旧单和应用积压回执时，按同一个承运引用核对业务表和收件箱。继续复用[原意图与收件表](../../labs/python-carrier-create-unknown/verify.py)。两方证据矛盾时暂停这一票，先查原始凭据。不能用业务表里的号码自行补一条匹配回执。

- 本地只用 HTTP 和 SQLite 时，首次发送调 `start()`，恢复用 `reconcile()`。真正的未知单仍查原引用。已有回执却退回待创建的票不再发送。单条 `accept()` 成功也不能解除整票冲突。
- 若已用 [JetStream 登记复查](#receipt-redelivery)，读取 `ticket_status()`，还要等收件关联完整。消息都已确认也要核对主单。仅防止本地旧档覆盖时，无需引入消息服务。
- [复现与证据](../../labs/python-carrier-create-unknown/README.md#intent-recovery) · [回环 HTTP 测试](../../labs/python-carrier-create-unknown/verify_evidence.py) · [消息确认后的检查](../../labs/python-carrier-create-unknown/verify_delivery.py)。2026-12-19 在 SQLite 3.50.4/WAL 分别联调回环 HTTP 和 NATS JetStream 2.15.3。两票各创建一次，异常票保持暂停，另一票独立恢复。仅验证局部覆盖。若意图与全部凭据一起退回旧版，需独立对账来源。

<a id="conflict-review"></a>

## 冲突已经拒绝，为什么重启后还得暂停发货？

已登记 A 只能证明收到过 A。另一份有效回执 B 若与它矛盾，就不能根据旧状态继续自动交运。接收回执时用 [`accept()`](../../labs/python-carrier-create-unknown/verify.py) 在同一写事务里比较分类快照并保存冲突。任务恢复时用 `reconcile()` 读取整票结果。

| 已提交的证据 | 恢复结果 | 接下来怎么做 |
| --- | --- | --- |
| 本票仍为 `READY`，没有快照、收件或冲突 | `NOT_STARTED` | 只有成功把 `READY` 改为 `UNKNOWN` 并提交的 Worker 才能首次发送 |
| 已提交 `UNKNOWN`，还没有有效运单 | `UNKNOWN` | 按原引用限次查询，长期查不到则人工核对 |
| 旧档覆盖后与收件记录矛盾，或仅有快照而无回执 | `REVIEW_REQUIRED` | [暂停并核对原始凭据](#intent-recovery)，不能据此再发创建 |
| 状态与历史一致，已收件但未处理完 | [`PENDING_RECEIPT`](#receipt-inbox) | 先重放本票收件箱，处理失败时暂停 |
| 已保存 A，恰有一条匹配 A 的回执，没有积压或冲突 | `FOUND` | 复用 A，交运和平台回写仍各自核验 |
| 已保存 A，也记录了不同的 B | `REVIEW_REQUIRED` | 停止自动查单与创建，核查两份凭据。同一 B 乱序重放只保留一条，重放 A 也不解除核查 |

2026-12-14，macOS 26.5 ARM64、CPython 3.13.7、SQLite 3.50.4。先运行上方命令，再运行 `python3 -B labs/python-carrier-create-unknown/verify_restart.py`。在[真实子进程测试](../../labs/python-carrier-create-unknown/verify_restart.py)中，冲突提交后强停进程，接手者重开原库仍返回待核查，保留 A 和 B，没有额外查单或创建。另一票正常返回 `FOUND`。

若冲突写入失败，现在从[已提交的收件箱](#receipt-inbox)重试原回执。已发生的交运也不能靠这项检查撤销。[建表、失败重试及实测输出](../../labs/python-carrier-create-unknown/README.md#conflict-review)只覆盖本机 SQLite 与回环 HTTP 合成承运端，未接真实渠道或人工审批系统。

<a id="receipt-inbox"></a>

## 冲突还没写成，重启会误把原运单当成功吗？

**A 已入账，B 只在内存里时会有这个风险。** 若上游无法保证重投，建议在查单响应入口先提交一份本地收件记录，再处理这票的全部待处理回执。无需再查一遍来猜 B 是什么。这个办法多一次写入，适合能在同机保留 SQLite 文件的小型服务。多实例需要共享持久状态，当前例程未验证跨主机协调。

- 在 [`verify.py`](../../labs/python-carrier-create-unknown/verify.py) 的 `accept()` 中先用 `stage_receipt()` 保存有效分类快照，按引用和快照去重。若 B 首次收件失败，单看数据库仍可能返回 A 的 `FOUND`。此时须暂停。已保存原消息时可用[首次入库前的重投路径](#receipt-redelivery)，没有副本时需人工核实。
- 恢复时调用 `reconcile()`。有 `PENDING_RECEIPT` 时先从本票收件箱按序处理，冲突记录和处理结果一起提交。失败保留原件，禁止交运。处理后若 A 和 B 不同，保留 A 并返回 `REVIEW_REQUIRED`。单条回执匹配成功不能解除整票核查。
- [运行命令、表结构与结果](../../labs/python-carrier-create-unknown/README.md#receipt-inbox) · [强停与独立重读](../../labs/python-carrier-create-unknown/verify_restart.py)。2026-12-14，macOS arm64、CPython 3.13.7、SQLite 3.50.4/WAL。分别在 B 收件提交后、处理提交前、恢复提交后强停，另验处理标记写失败。新进程恢复后仅一条冲突。该票总共两次回环查单，零次创建。未测真实承运商、掉电或检查后新回执与外部交运的竞争。

<a id="worker-killed"></a>

## Worker 在发送前或承运方已创建后被强停

[跨进程 SQLite＋回环 HTTP 实测](../../labs/python-carrier-create-unknown/README.md#worker-killed) · [运行代码](../../labs/python-carrier-create-unknown/verify_restart.py)。真实杀掉本地 Worker 后，新进程从库里拿原引用，不换号、不重发。已创建但第一次不可见，继续查才恢复原运单（1 次创建、2 次查询）；发送前强停，第一次查询同样空（0 次创建、1 次查询），仍标未知。对真实渠道的空结果不作「已确认未发」的推断。

这验证单机进程中断与重开，不等同于集群接管或 MySQL/租约联调。已有 MySQL 的服务可复用状态迁移与核对步骤，任务领取按[发货任务超时重领](shipment-task-lease-recovery.md)独立设计；不能用重领取代判断真实的承运状态。

若问题是发货以前用户改地址、或旧任务携带旧版本，见[默认地址与发货快照](shipment-address-snapshot.md)。已有承运意图和结果未知时不转发同一单到新的地址。


有商城包裹与原行余量时，另见[MySQL＋回环 HTTP 按原承运号恢复](shipment-order-line-allocation.md#handoff-original-reference)：实际核对查询不匹配时不能释放包裹的两件原行分配。这个例程与上面的 SQLite 进程强停、分类运单集合各自独立，不声称合并验证。

<a id="receipt-redelivery"></a>

## 第二份运单还没写入收件箱就停机，第一份能直接采信吗？

**不能仅凭第一份的 `FOUND` 放行。** 假设第一份回执是主单 A，另外还发起了一次复查。B 若在入库前丢失，单查本地收件箱看不到它。应在发起复查前持久登记该票仍欠一份回执。待收期间返回 `AWAITING_RECEIPT`，不要交运、换号下单或猜测缺失的内容。

| 已有条件 | 建议路径 | 取舍 |
| --- | --- | --- |
| 原回执已在本地提交 | 用[本地收件箱](#receipt-inbox)恢复 | 省去消息服务，不能还原从未写入的响应 |
| 已有 JetStream，复查结果能先写入消息流 | 用[逐条重投与收件关联](../../labs/python-carrier-create-unknown/verify_delivery.py) | 服务端保留原消息，SQLite 判重并核对整票。要维护预登记、发布确认、关联记录和保留期限 |
| 只有一次性 HTTP 响应，上游没有可靠副本 | 暂停并核查，必要时按原引用复查 | 新查询可能已看不到旧回执，不能承诺恢复同一份结果 |

在查单适配器取得发布确认后，绑定预登记的票号和消息流序号。消费者按此绑定核对回执，复用 [`stage_receipt()`](../../labs/python-carrier-create-unknown/verify.py) 持久收件，再提交收件关联，最后逐条确认消息。需要判断整票时调用 `ticket_status()`。关联齐全后才走本地恢复，有冲突仍返回 `REVIEW_REQUIRED`。确认消息只表示已保存处理所需的证据。

已准备好 NATS Server 2.15.3 和 nats-py 2.13.0 时，在仓库根目录运行 `python3 -B labs/python-carrier-create-unknown/verify_delivery.py "$(command -v nats-server)"`。也可用[隔离安装命令与结果对照](../../labs/python-carrier-create-unknown/README.md#receipt-redelivery)。

2026-12-15，CPython 3.13.7、SQLite 3.50.4/WAL 与本机 JetStream 单节点联调。强停三次、正常重启一次消息服务后，原消息第 4 次投递才确认。A 不变，B 只产生 1 条冲突。另一票内容一致，补齐关联才恢复 `FOUND`。范围限每票一次预登记复查，回执为合成输入。未验真实渠道、HTTP 到消息流的可靠投递、多机接管或外部交运。

<a id="wrong-ticket"></a>

## 复查甲票却收到乙票的引用，怎样不挡住下一票？

**甲票继续暂停，可靠保存错票证据后才确认这条消息。** 前提是已用发布确认或[原位置核验](#lost-puback)把流和序号绑定到甲票，响应本身完整，且甲乙两票可以独立处理。正文中的乙票引用不能决定写入哪张票。若业务要求整批按序核准，或没有可信绑定，先停下核查。

| 核对结果 | 建议处理 |
| --- | --- |
| 消息比绑定先到，或写库失败 | 不确认，等待绑定或存储恢复后[原样重投](#receipt-redelivery)。不要仅凭重试次数判断错票。 |
| 已绑定甲票，回执完整但引用指向乙票 | 在 [receive](../../labs/python-carrier-create-unknown/verify_delivery.py) 开启 `isolate_mismatch=True`，保存原文、甲票引用及流位置，提交后逐条确认。甲票为 `QUARANTINED`，不把报文改投给乙票。乙票仍须收到自己的回执。 |
| 引用确实是甲票，但运单号变了 | 走[同票冲突核查](#conflict-review)，保留两份有效凭据，结果为 `REVIEW_REQUIRED`。 |
| 仅有 HTTP 应答，没有持久消息 | 先看[本地收件箱](#receipt-inbox)。首次落库前已丢失且没有副本时，只能按原引用核实。 |

2026-12-16 在 Mac 验证单节点 JetStream 2.15.3 与 SQLite 3.50.4 联调。安装指定版本后，在仓库根运行 `python3 -B labs/python-carrier-create-unknown/verify_quarantine.py "$(command -v nats-server)"`。待确认与待投递都归零时，甲票仍隔离，乙票凭自己的回执恢复 `FOUND`。限固定流、每票一次复查，未接真实承运商或自动解除隔离。

[依赖、故障时序及实测输出](../../labs/python-carrier-create-unknown/README.md#wrong-ticket) · [分类校验](../../labs/python-carrier-create-unknown/verify.py) · [两票状态与强停断言](../../labs/python-carrier-create-unknown/verify_quarantine.py)

<a id="saved-before-send"></a>

## 查单回执已保存，发布进程还没发送就退出，重启后怎么办？

**解决什么问题？** 已取得承运方的复查响应，发布者把原文与计划提交到 SQLite 后退出。消息可能尚未入流，也可能只是没拿到发布确认。需要把原件送进收件箱，不能重新创建运单。

**建议怎么用？** 对低并发、每票一次复查且物理流与主题不复用的场景，首次发送和接手都走[同一发布入口](../../labs/python-carrier-create-unknown/resume_publication.py)。只在原位置仍是下一位时带原流名及预期末序号发送。超时、抢位失败或位置已经存在时，按[原计划与流身份](../../labs/python-carrier-create-unknown/generation.py)核实原位。只有核对成功才绑定，再由[收件端](../../labs/python-carrier-create-unknown/intake_generation.py)入库后确认。另一票占位、已删或换流时暂停，不改计划、不向流尾追加。

如果创建请求本身中断，先[按原承运引用查单](#worker-killed)。回执没有留存就无法保证恢复原文。已入固定流只缺绑定看[丢失发布确认](#lost-puback)，已入本地收件箱只需[恢复处理](#receipt-inbox)。这些路径都不代表允许运单交运。

在仓库根执行 `python3 -B labs/python-carrier-create-unknown/verify_resume.py "$(command -v nats-server)"`。2026-12-18，macOS arm64、SQLite 3.50.4、NATS Server 2.15.3、nats-py 2.13.0。[双进程断言](../../labs/python-carrier-create-unknown/verify_resume.py)确认两名发布者都读到空流，最终只有一条消息和一条收件记录。另测发布超时、绑定回滚和两票抢位。仅本机文件流和合成承运响应，未测承运商接口、跨机接管或掉电。见[最小依赖、调用顺序及证据](../../labs/python-carrier-create-unknown/README.md#saved-before-send)。

<a id="lost-puback"></a>

## 查单回执已经写入，丢了发布确认怎样补绑？

**先确认丢的是发布端的 PubAck，还是收件端的 ACK。** 如果消息位置已绑定，仅收件确认丢失，走[原消息重投](#receipt-redelivery)。如果回执还未发布且没有副本，先暂停，按原承运引用核查。不能承诺找回相同的响应。

对已经入流、发布位置未知的回执，若查单适配器在发送前已把发布编号、原文和流末序号 L 固定到 SQLite，并用 JetStream 的预期末序号约束发布，可按[原始计划核对位置](../../labs/python-carrier-create-unknown/verify_publication.py)。只读该流的 L+1，核对主题、发布编号、发布条件与原文后再绑定到原票。不能看流尾或由回执自报票号决定绑定。若其他发布先占位、消息已被清理或缺少可信计划，继续暂停。

- 适合单一固定流、写入竞争较低、每票一次预登记复查的服务。高并发下不同票也会互相抢位。相同请求重试沿用原条件。SQLite 写入失败后可重查，补绑本身不放行交运。
- [收件处理](../../labs/python-carrier-create-unknown/verify_delivery.py)继续核对整票。主单变化要保留原件并暂停，引用指向别票则[隔离错票](#wrong-ticket)。
- 运行 `python3 -B labs/python-carrier-create-unknown/verify_publication.py "$(command -v nats-server)"`。[依赖、输出与反例](../../labs/python-carrier-create-unknown/README.md#lost-puback)记录了 2026-12-16 在 Mac 上用 NATS Server 2.15.3、nats-py 2.13.0、SQLite 3.50.4 的联调。重启后从序号 1 补绑，收件后甲票因主单变化待核查，序号 2 的乙票恢复 `FOUND`。合成承运回执，未接真实渠道，也未验证同名流重建。

<a id="stream-generation"></a>

## PubAck 丢失期间同名流被重建

如果回执流可重建，不用「同名、同序号、同原文」当旧流证据。优先让首次发布和恢复都固定到不复用的代号物理流/主题。必须保留同名时，在发布计划记录原业务代号与服务端创建时间；读原位置前后核对两者，无法证明原身份就继续暂停，不新绑、不重发。

[步骤及适用边界](../../labs/python-carrier-create-unknown/README.md#stream-generation) · [身份限定代码](../../labs/python-carrier-create-unknown/generation.py) · [同名、同序号及同字节对照](../../labs/python-carrier-create-unknown/verify_generation.py)。JetStream 2.15.3 + SQLite 3.55.0 测得原流可补绑一次，改代或创建时间变化不绑；首次查流后重建也不绑。本段仅验证恢复绑定；不复用物理地址时，可继续看[后续消费门禁](#qualified-intake)。灾备克隆和生产接入须另验。

<a id="qualified-intake"></a>

## 已绑旧票还没收件，Worker 已开始读新流

把代号放进不复用的物理流名和主题。SQLite 保存旧单的完整绑定；Worker 按 Broker 投递元数据核对原流、原序号和主题，再核对正文，写收件箱后才 ACK。已经提交但 ACK 未完成时，原流重投只查询并确认原收件；从新流读到同号同字节时不推进旧单。

[接入与运行](../../labs/python-carrier-create-unknown/README.md#qualified-intake) · [本地收件代码](../../labs/python-carrier-create-unknown/intake_generation.py) · [真实拉取、回滚与重投](../../labs/python-carrier-create-unknown/verify_intake_generation.py)。2026-12-16，JetStream 2.15.3 与 SQLite 3.55.0 联调：新流序号 1 未确认、旧流两次中断后领回并确认，只有一条旧流回执。未验证同物理名灾备、死亡信件流程、实际运单状态写回或承运调用。

<a id="malformed-receipt"></a>

## 查单回执缺主单，怎样让下一票继续收件？

**解决什么业务问题？** 甲票查单回执只含子单，或 JSON 截断、字段重名。消费者一次只允许一条消息待确认，反复重投会挡住乙票。希望乙票独立收件，甲票仍可查到原文并保持暂停。

**建议怎么使用？** 仅当两票独立、物理流名和主题不复用、发布前已保存可信原文且有人工核查渠道时，开启坏回执隔离。需要整批按序核准时保持[默认暂停](#qualified-intake)。回执完整却指向别票，另看[固定流错票处理](#wrong-ticket)。原文与发布计划不符时不能套用这两种隔离。

1. [查单适配器](../../labs/python-carrier-create-unknown/generation.py)保存原票、流代号、预期位置、发布编号和原始字节，按原流核实绑定。JetStream 持久拉取消费者负责重投。
2. [收件端](../../labs/python-carrier-create-unknown/intake_generation.py)调用 `await receive(db, None, msg, isolate_malformed=True)`。SQLite 按投递位置反查唯一绑定，校验主题、发布编号和字节。缺主单或无法解析时存入待核查记录，提交后才确认。未绑定、同一位置另有完全匹配的发布计划（即使尚未绑定）、证据冲突或写入失败均不确认。
3. [实测步骤与判据](../../labs/python-carrier-create-unknown/README.md#malformed-receipt)和[可运行断言](../../labs/python-carrier-create-unknown/verify_malformed.py)。已备依赖时，在仓库根运行 `python3 -B labs/python-carrier-create-unknown/verify_malformed.py "$(command -v nats-server)"`。

2026-12-17，macOS arm64，JetStream 2.15.3、nats-py 2.13.0 与 SQLite 3.50.4 联调。隔离写入回滚后无确认，提交后进程退出再重投仅一条证据。积压归零时只有乙票进入正常收件箱。甲票按原引用核查，不能换号重下或直接交运。未接真实承运商，未验证人工解锁或历史表迁移。

<a id="grpc-freight-preview-cancel"></a>

<a id="preview-cents"></a>
## 发货预览没返回运费却显示包邮，怎么区分？

只读运单预览按非负整数分报价时，建议在计价服务显式填写金额，预览服务转发前检查字段是否存在。只有明确的 0 分才显示免运费。漏传或负数显示报价不可用，核对上游后按原引用重查。不要触发创建运单。若运费支持负向调整，需要单独约定调整项。多家承运商选择或两仓合计另查[结算询价](carrier-quote-deadline.md)。

[协议](../../labs/grpc-python-freight-cancel/freight.proto) · [预览入口与回归](../../labs/grpc-python-freight-cancel/verify.py) · [运行命令、旧版兼容与实测](../../labs/grpc-python-freight-cancel/README.md#preview-cents)

## 只读发货预览关闭后，怎样停止下游运费查询？

预览查询不是创建运单。已有 Python gRPC 时，预览服务用本次 RPC 的剩余时间限制下游，用入站终止回调取消正在等待的下游调用，计价服务自己停止不再需要的工作。正常结果继续返回，失败不能当作 0 元。如果是在查已提交但回包丢失的创建动作，仍按原业务号复核，不能用取消推断未创建。

2026-12-19 真实 gRPC 双跳回环：错误路径在页面超时后仍算出 ¥17.49；修正后超时和提前取消均停下，普通查询仍返回同一报价。[依赖、接入和运行](../../labs/grpc-python-freight-cancel/README.md) · [Protobuf 契约](../../labs/grpc-python-freight-cancel/freight.proto) · [双跳断言](../../labs/grpc-python-freight-cancel/verify.py)。

<a id="partial-carrier-reference"></a>

## 只收到运单号没收到账户，为什么 SQLite 外键仍然通过？

可空复合外键有一列 NULL 即不要求匹配。未知状态保持正式回执两列都空，CREATED 要两列都存在、账号与意图一致，并且外键对上正式运单。旧数据不能只用外键检查，另核对状态与半空键。真实 SQLite 验证无效更新保持 UNKNOWN，正确回执提交后才可见。仍须在业务层核对原请求身份。

[接入与命令](../../labs/sqlite-carrier-composite-reference/README.md) · [建表](../../labs/sqlite-carrier-composite-reference/schema.sql) · [真实文件实测](../../labs/sqlite-carrier-composite-reference/check.py)

<a id="sealed-local-review-batch"></a>

## 本地复查扫一票就改排序，为什么同一批又看到了它？

SQLite 同连接在遍历期间改索引排序，后续游标结果不固定。按批次号在短事务内先读完有上限的候选，再合写优先级和逐票计划。新来票在新批次进入，同号重试只读原计划。这里只生成本地查单计划，出网复核继续用[原创建意图和引用](#intent-recovery)，不能把计划当已查或已创建。

[接入、限制和命令](../../labs/sqlite-carrier-plan-scan/README.md) · [真实 SQLite 文件断言](../../labs/sqlite-carrier-plan-scan/verify.py)。2026-12-21，反例先后 7、8、7；方案只安排 7、8，失败无计划，重连同号仍回原两票，新来的 6 下一批才取。未联调承运商或多进程调度。
