# 盘点扫码重传后，怎样查出每个仓库真正的盈亏？

## 解决什么业务问题？

东仓账上有两件，实际只扫一件。手持机丢了回执又发一次，按收到的行数统计就会平账。即使每笔扫码都可靠，西仓多出的一件也可能抵消东仓的缺口。目标是同一流水只计一次、不同流水分别计数、同号异内容先复核，按仓和 SKU 输出实扫减账面。

## 建议怎么使用？

有设备离线风险时先[核对设备完成标记](#devices)。已封账且要算盈亏金额时看[按仓和 SKU 计价](#valuation)。先问扫码器重试时能否保留原流水号，以及账面和实扫能否固定在同一盘点批次。没有稳定流水号时，两件相同商品各扫一次与一件重发无法区分，先补采集协议。不要按 SKU、数量或相近时间猜重复。

| 前提 | 选择与取舍 | 本机证据 |
| --- | --- | --- |
| 上游已完成去重，已有两份完整清单 | [Counter 有符号差](../../labs/python-counter-inventory-balance/verify.py)在内存中合并同仓同 SKU，省去数据库，无法识别重传 | 两边各 12 件，盘盈和盘亏各 5 件 |
| 单机接收多次提交，需跨连接重试 | [SQLite 流水](../../labs/python-counter-inventory-balance/ledger.py)持久保留不同内容，再交 Counter。写入串行，需留存原始流水 | [并发、锁忙、冲突及批次隔离](../../labs/python-counter-inventory-balance/verify_ledger.py) |

## 接在哪里，怎样复核？

1. 盘点开始时冻结账面清单。每个租户独立文件，批次号不复用。扫码终端为每次实际扫描分配批次内全局唯一的事件号，离线重传保留原号。设备本地序列需先带上设备标识。
2. 接收端初始化文件，提交成功后才确认。相同批次和事件下，仓、SKU、件数也相同才算重放。锁忙时限次退避并用原号重试，未确认保留待传记录。封账前内容冲突返回人工复核状态，不能靠换号补发。
3. 临时查看用 review。正式出表用下方封账流程。读取时一条查询同时检查冲突和取数。冲突保留所有版本，核对原始凭据后用新批次复盘，旧批次留档。结果为空只表示当前快照无差异，不能证明收齐或自动授权调库存。
4. 从仓库根目录按[运行说明与实测输出](../../labs/python-counter-inventory-balance/README.md#scan-ledger)核对。CPython 3.13.7、SQLite 3.50.4、macOS 26.5 arm64，2026-12-28 两条路径均实测。使用合成数据和真实本地文件，未验实际手持机、自动收齐设备完成标记、多门店离线合并或盘亏分摊。

若问题发生在下单争抢库存，改查[结算预留](checkout-stock-reservation.md)。盘点期间另一连接已改库存而看板未刷新，查[旧库存展示](stock-display-out-of-order.md)。

<a id="seal"></a>
## 盘点封账时还有手持机在补传，哪张表算数？

用 [seal](../../labs/python-counter-inventory-balance/ledger.py) 返回的已保存差异表。临时查询 review 不阻止后续写入。若上游能完全停写且只做一次性核对，可直接使用去重后的 Counter 清单。

1. 先按设备名册收齐本批完成标记与独立的最终流水明细。缺设备或清单未知就继续等待，不能用接收库反推应收清单。此处从外部提供完整清单开始验证。
2. SQLite 在同一个写事务内核对流水号、仓、SKU 和件数，再保存输入快照与差异表。补传先提交时，清单少列一笔就拒绝封账。补齐或查清差异后再试。存在同号冲突则先复核。
3. 封账先提交时，同内容重传可以确认。收到 closed 时查[迟到件档案](#late)，保留迟到原件，转人工核实或新批复盘，不能按已入账确认。封账响应丢失可重发原请求取回结果，换账面数量或换清单会被拒绝。

[并发验证代码](../../labs/python-counter-inventory-balance/verify_seal.py) · [命令与输出](../../labs/python-counter-inventory-balance/README.md#seal)。2026-12-28，同上 Mac 与 SQLite 版本，两轮各 20 次竞争。未验跨机协作、迟到件自动归档或库存调整。

<a id="valuation"></a>
## 盘点总件数没差，为什么还亏了钱？

**建议** 同一 SKU 在不同仓库成本不同时，保留每仓的有符号差额，分别按仓和 SKU 匹配本批核准的单价分。东仓少 1 件，成本 1200 分，西仓多 1 件，成本 500 分。合并件数得到零，按行号套用乱序价格甚至会算成赚 700 分。正确结果是盘盈 500 分、盘亏 1200 分、净亏 700 分。

- 只核件数时用[盘点封账](#seal)。需要固定金额时，在同一 SQLite 文件上调用 [value_batch](../../labs/numpy-inventory-cent-overflow/valuation.py)，读取已封账的差异行。提供独立核准且只含差异项的成本清单。按批次、仓和 SKU 核对，禁止把缺价当作零。
- [NumPy 金额计算](../../labs/numpy-inventory-cent-overflow/value.py)分别汇总正差与负差绝对值，乘法前提升位宽。任一边超出有符号 BIGINT 则停止，即使净额很小也不写入。已封账但计价失败时保留原差异，查清成本再重算。
- 每批只保留一次计价。并发时首个成功提交的快照生效，原内容可重试，改价拒绝。先到的价格未必正确，务必先完成审批。需要重新估值时另外保留经批准的调整记录。本例不做自动调账、跨币种换算或审批。

[验证脚本](../../labs/numpy-inventory-cent-overflow/verify_snapshot.py) · [环境、命令和结果](../../labs/numpy-inventory-cent-overflow/README.md#valuation)。2026-12-28，SQLite 3.50.4 与 NumPy 2.3.5 本机文件联调两轮，覆盖乱序、缺价、并发异价、越界回滚和重开读回，未接实际成本系统。

<a id="devices"></a>
## 盘点手持机零扫码，怎么判断它确实没扫还是尚未联网？

开盘前从排班系统固定设备名册。每台设备结束时声明最后流水序号，零笔也要明确报 0。缺标记时等设备恢复，不能把沉默当作零。若上游已可靠收齐完成清单，可沿用[外部清单封账](#seal)。

接收服务使用 [register、finish 和 seal](../../labs/python-counter-inventory-balance/ledger.py)，封账固定传 `require_devices=True`。盘点完成标记先到流水未齐时，不出正式差异表。等补齐原流水后重试，不得把设备从名册删掉。需设备逐批连续编号，跳号合法的系统另用独立明细清单。

[命令与证据](../../labs/python-counter-inventory-balance/README.md#devices) · [双连接测试](../../labs/python-counter-inventory-balance/verify_devices.py)。2026-12-29，macOS arm64、Python 3.13.7、SQLite 3.50.4。两轮均拒绝缺名册、缺完成标记和断号。补齐后东仓少一件，重复封账结果一致。未验真实手持机或跨库同步。

<a id="late"></a>
## 盘点封账后补传归档，怎样保留证据又不改变原差异表？

若终端会离线重传，在接收接口用 [accept](../../labs/python-counter-inventory-balance/ledger.py)。封账后原样重发返回 replay。已封账扫码同号改件数或出现新流水时，SQLite 将不同内容存入 late_scans，提交后返回 closed。它表示原批拒收入账。若只关心已经封账的数字，重读原封账结果即可，别把待核记录加回去。

只查未处理项时看[复核决定](#review-decision)。复核人员按批次查 late_scans，保留原始凭据。写入失败让终端按原号重试。查明确有差异时另开复盘批，不能直接改旧表。[命令与证据](../../labs/python-counter-inventory-balance/README.md#late) · [并发与失败测试](../../labs/python-counter-inventory-balance/verify_late.py)。

2026-12-29，Python 3.13.7、SQLite 3.50.4，两轮各 8 个连接重复提交同一迟到件，均只新增一条。另验归档失败后重试和同号多种件数，原表仍为东仓少一件。未验设备端原始报文留存或自动调整库存。

<a id="review-decision"></a>
### 盘点迟到件复核冲突，怎样避免同号多种件数被一起销项？

只查原件用[迟到归档](#late)。单机复核后台用 [SQLite 决定表](../../labs/python-counter-inventory-balance/review.py) 逐批次、流水、仓、SKU 和件数登记。首个提交生效，回包丢失按原请求号和内容重传。2026-12-30 SQLite 3.50.4 [实测](../../labs/python-counter-inventory-balance/verify_review.py)两人竞争后另一个件数仍待核，锁忙和写失败恢复后原封账不变。见[接入与证据](../../labs/python-counter-inventory-balance/README.md#review-decision)。未验人员授权、复盘工单和调账。
