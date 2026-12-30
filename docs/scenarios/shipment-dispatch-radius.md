# 仓库附近 650 米内的待配送运单，怎样查全再合单？

**解决什么问题？** 配送员从仓库出发。按仓库所在网格加一圈邻格查找，可能漏掉实际在半径内的收货点。目标是列出指定仓库同一份待配送快照中所有球面距离不超过 0.65 公里的运单，每个运单号只出现一次。

**建议怎么使用？** 要从附近列表直接领单，先看[保留预览时的领取版本](#preview-claim)。反复查询且运单有改址或领取时，看[增量预览](#radius-changes)。小批量且不能漏单时，给 [complete_radius](../../labs/h3-shipment-neighborhood/shipment_cells.py) 传完整快照。H3 按原始经纬度计算球面距离，按未舍入的距离升序，同距按运单号排序。不要先删掉邻格外的记录。

| 已验做法 | 适用条件 | 代价与限制 |
| --- | --- | --- |
| 全量计算 | 快照能放进内存，需要查全 | 每条都要算距离，还需保存去重结果并排序 |
| [三维索引加 H3 复核](#radius-index) | 同一大批快照反复查不同中心或半径 | 额外建树和内存开销，更新后要重建 |
| 网格分桶后查一圈，再计算距离 | 已维护分桶，只需附近候选 | 可少算距离，但过滤只能剔除远点，无法补回漏单 |

## 接入和恢复

1. 派单服务先按仓库、可配送状态和截止时间固定输入。使用[发货地址快照](shipment-address-snapshot.md)对应的坐标，统一坐标系，顺序为纬度、经度。示例不做地址解析。
2. 按[安装、调用与输出](../../labs/h3-shipment-neighborhood/README.md#complete-radius)运行 [verify.py](../../labs/h3-shipment-neighborhood/verify.py)。核对同一收货点距离 0.644895 公里，网格相隔两步，一圈漏掉它，全量返回 A、B、edge。
3. 同号同坐标去重，同号不同坐标或非法坐标拒绝本批，核准来源后重新生成完整快照。相同输入换序重跑结果不变。
4. 距离计算只生成候选。需要领取时看[整批条件更新](#batch-claim)。多人抢单时还需在业务库按待配送状态和版本条件领取，抢占失败重新选单。未知结果先查领取记录，不能仅凭列表重派。

2026-12-27，macOS 26.5 arm64，Python 3.13.7、H3 Python 4.5.1、Core 4.5.0，合成坐标实测。以上筛选实验未验并发领取、路网里程、时效、车辆载重或最优路线。按行驶距离承诺配送时需另查路线服务。

<a id="batch-claim"></a>

## 两名配送员各选两单，其中一单相同，怎么避免各领到半批？

**建议** 单仓、固定半径、共用本机 SQLite 文件时，在领取接口调用 [claim](../../labs/h3-shipment-neighborhood/dispatch.py)。先用 candidates 展示范围内的运单号和版本。提交时带上原选择、唯一请求号及已认证的配送员标识。若仅做路线预览，沿用上面的距离筛选，无需占单。

- SQLite 取得写锁后先核对回执。新请求由 H3 重算距离，按运单号、原版本及尚未领取三个条件更新。任何一单不符，连同回执一起回滚。所有修改地址的入口必须递增版本。
- 领取失败时刷新列表重新选择，使用新请求号。回复丢失时用原请求和原明细重试，先查回执再看可用性。只变顺序允许重放，换人或换单拒绝。整批退回后重试原领取会返回 released，见[退回与重新领取](#batch-release)。
- SQLite 同时只允许一个写者，适合本机小批次。多机独立库不能这样互斥。后台任务领取后崩溃另看[租约接管](shipment-task-lease-recovery.md)。

按[安装和输出](../../labs/h3-shipment-neighborhood/README.md#batch-claim)准备环境，运行[双连接测试](../../labs/h3-shipment-neighborhood/verify_dispatch.py) `python3 -B labs/h3-shipment-neighborhood/verify_dispatch.py`。核对首轮只占两单，败方剩余单仍可选。2026-12-27，H3 Python 4.5.1、SQLite 3.50.4 本地联调，未接实际配送终端。

<a id="batch-release"></a>

## 配送员退回合单后，怎样防止旧请求抢回运单或撤掉别人的新领取？

**建议** 仅在取货前、允许整批回到公共池时用 [release](../../labs/h3-shipment-neighborhood/dispatch.py)。如果只是没收到领取回复，先重放原领取查结果。需要指定接手人时，先退回再领取会给其他人抢走的机会，不能保证定向交接。

1. 退回接口使用已确认成功的原领取号和服务端认证的配送员身份。SQLite 同一事务核对领取人、整批归属和原版本，清空占用、逐单升版并保留退回凭据。任一行不符则全部回滚，查明地址变更或归属异常后人工处理。
2. 退回回复丢失，重连并用相同参数重试。原领取和退回均返回 `released`，只表示原批次已退，不保证现在仍空闲。未知领取号不会预先取消未来请求，先查明原领取结果。
3. 新人刷新 H3 半径候选后用新号和新版领取。旧版不能复领。若还允许确认取货，使用[同库终态裁决](#pickup)，禁止用退回接口处理已出库实物。

按[命令及输出](../../labs/h3-shipment-neighborhood/README.md#batch-release)运行[双连接退回测试](../../labs/h3-shipment-neighborhood/verify_release.py)。2026-12-28，H3 Python 4.5.1 与 SQLite 3.50.4 实测两次退回只升一版，再领后迟到重试保留新归属。未验定向交接、跨机或实际配送终端。

<a id="pickup"></a>

## 配送员确认取货时后台同时退回，怎样避免同一批货被再次分配？

**建议** 单仓整批交接、所有入口共用一个 SQLite 文件时，让确认取货与退回争用原领取号下的唯一终态。只看 H3 候选列表无法判断已领取的单是否交接。仅查领取结果时重放原领取即可，别调用取货接口探测状态。

1. 在交接确认接口调用 [pickup](../../labs/h3-shipment-neighborhood/dispatch.py)，传原领取号和服务端认证的配送员。与 release 共用写事务入口，重核整批归属与版本。确认取货后保留占用，退回失败。退回先提交则升版回池，之后即使换人领取，旧取货请求也会失败。
2. 同一领取号重试取货返回 `already_picked_up`。这只证明库里已有确认记录。响应不明先重连核对，禁止据此再次交货。遇到冲突先停止交接，查原领取、整批明细和交接凭证。实物与记录不一致时隔离该批，人工核实，不能直接释放库存或自动改派。
3. 运行[双连接脚本](../../labs/h3-shipment-neighborhood/verify_pickup.py)，按[命令与证据](../../labs/h3-shipment-neighborhood/README.md#pickup)核对每批仅一条终态。2026-12-28，SQLite 3.50.4 与 H3 Python 4.5.1 实测两轮共 24 次竞争及重试。未覆盖分批取货、真实仓库扫码、物理交付与数据库之间的故障。

<a id="radius-index"></a>
## 配送大批量半径召回，怎样避免跨日期变更线合单漏单？

经度 179.999° 和 −179.999° 的点在赤道附近相距约 222 米，直接按经度差过滤会漏掉。对固定的待配送快照反复查询时，用 [RadiusIndex](../../labs/h3-shipment-neighborhood/radius_index.py) 把收货点投到三维单位球。SciPy 先取略宽的候选，H3 再逐单判断是否在半径内。单次查询优先用全量，免去建树。只查相邻一圈无法保证查全。

派单预览接口在同一批次复用索引，使用 query 返回的运单和距离。新快照校验失败就报告失败，不要把旧结果标作新版。领取时仍由数据库核对当前状态和版本。按[安装与核对步骤](../../labs/h3-shipment-neighborhood/README.md#radius-index)运行 [verify_index.py](../../labs/h3-shipment-neighborhood/verify_index.py)。

2026-12-29，macOS 26.5 arm64、Python 3.13.7、SciPy 1.15.3、NumPy 2.2.6、H3 Python 4.5.1 与 Core 4.5.0。两轮各 50,006 个去重运单，7 组查询逐项匹配全量。跨线 650 米查询由 4 个候选筛到 3 个。未测生产延迟、在线增量建树或索引接入领取事务。

<a id="radius-changes"></a>
## 配送改址后附近列表仍有旧单，怎样让已领运单从半径索引移除？

**解决什么业务问题？** 旧坐标可能仍在 650 米内，新地址却已移出。只过滤旧结果又会漏掉刚移入的运单。领取后应移除，退回时按当前地址重新加入。

**建议怎么使用？** 同仓单发布者能提供连续完整批次，变更量小而查询频繁时，用 [DispatchSnapshot](../../labs/h3-shipment-neighborhood/radius_index.py) 复用原树、屏蔽旧坐标并复核全部新增或改址点。变更多时重建[静态索引](#radius-index)。无法保证增量完整时取可信全量快照。预览不锁库存或运单，[整批领取](#batch-claim)仍要核对当前状态与版本。

[更新步骤与输出](../../labs/h3-shipment-neighborhood/README.md#radius-changes) · [逐项全量对照](../../labs/h3-shipment-neighborhood/verify_index.py)。2026-12-31 本机 SciPy 1.15.3 与 H3 Python 4.5.1 实测。未接在线变更流。

<a id="preview-claim"></a>
## 运单退回后旧列表还能领吗？

**解决什么业务问题？** 两次刷新之间，其他骑手领走又退回同一单。坐标和编号都没变，旧选择仍应失效。若提交时只按编号补查最新版本，就会把旧选择当作新确认。

**建议怎么使用？** 给同仓反复查询的列表用 [DispatchPreview](../../labs/h3-shipment-neighborhood/dispatch_preview.py)，从同一条 SQLite 查询冻结坐标与逐单版本。把选中的编号和原版本一起交给[整批领取](#batch-claim)。冲突后刷新并重新确认。小批一次性查询可直接用 dispatch.candidates，省去索引维护。

[接入、运行与核对](../../labs/h3-shipment-neighborhood/README.md#preview-claim) · [双连接验证](../../labs/h3-shipment-neighborhood/verify_preview.py)。2026-12-31 本机 SQLite 3.50.4、SciPy 1.15.3、H3 Python 4.5.1 联调，覆盖同址退回、改址往返和领取重试。每次刷新仍读全量，未验在线订阅。
