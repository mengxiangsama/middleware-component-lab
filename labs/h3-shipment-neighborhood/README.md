# H3 按六边形网格归组仓库配送点

从候选进入领取时看[重叠合单竞争](#batch-claim)。要查全半径内运单，先看[一圈漏单与全量筛选](#complete-radius)。只需要局部候选时，可以先按 H3 网格给收货坐标分桶，再取仓库所在格及周边网格中的订单作为合单候选。配送规则有距离上限时，对候选逐单计算球面距离，保留符合范围的收货点。

| 组件 | 在项目里的用法 |
| --- | --- |
| 订单服务或派单程序 | 提供运单号与收货经纬度，按网格保存或汇总待配送运单。 |
| H3 Python | 用 `latlng_to_cell` 计算网格 ID，用 `grid_disk` 取得中心格和相邻格。 |
| 配送距离规则 | 对候选的原始坐标调用 `great_circle_distance`，按公里筛选并排序。 |

## 接入步骤

1. 用纬度、经度顺序传入坐标。本例固定分辨率 8，将每笔待配送运单放进对应的 H3 网格桶。[归组与筛选代码](shipment_cells.py)
2. 用同一分辨率计算仓库所在格，调用 `grid_disk(仓库网格, 1)`，取中心格及一圈邻格的运单。
3. 取运单的原始坐标与仓库坐标计算球面距离。本例保留距离不超过 0.65 公里的候选，并按距离从近到远排列。网格圈数决定候选覆盖范围，调整业务半径时需要核对候选网格的覆盖边界。

## 运行与验证

从仓库根目录运行。示例使用 Python 3.13、H3 Python 4.5.1 和 H3 Core 4.5.0。依赖下载安装到临时虚拟环境，脚本读取五个合成坐标。

```sh
(
  set -eu
  venv_dir=$(mktemp -d)
  trap 'find "$venv_dir" -depth -delete' EXIT
  python3 -m venv "$venv_dir"
  "$venv_dir/bin/python" -m pip install --no-cache-dir -r labs/h3-shipment-neighborhood/requirements.txt
  "$venv_dir/bin/python" -B labs/h3-shipment-neighborhood/verify.py
)
```

实测五笔运单落入四个格，仓库所在格有两笔。一圈候选包括 `shipment-101` 至 `shipment-104`。`shipment-104` 的球面距离是 1.013 公里，从候选中筛除。`shipment-105` 位于候选网格之外。

| 实际入选运单 | 球面距离（公里） |
| --- | ---: |
| shipment-101 | 0.131 |
| shipment-102 | 0.250 |
| shipment-103 | 0.598 |

## 官方资料

- [H3 Python v4.5.1 发布说明](https://github.com/uber/h3-py/releases/tag/v4.5.1)
- [H3 坐标索引](https://h3geo.org/docs/api/indexing/#latlngtocell)
- [H3 网格遍历](https://h3geo.org/docs/api/traversal/#griddisk)
- [H3 球面距离](https://h3geo.org/docs/api/misc/#greatcircledistancekm)

<a id="complete-radius"></a>

## 仓库附近的运单为什么会漏掉？

[配送合单场景](../../docs/scenarios/shipment-dispatch-radius.md)中，仓库为 (31.2302, 121.47)，收货点为 (31.2359119, 121.4688244)。分辨率 8 下两格之间要走两步。固定一圈不能保证覆盖 650 米。改成两圈只解决这个样本，不能据此保证其他位置和半径。

从仓库根在独立虚拟环境运行[回归](verify.py)，再进入示例目录调用[全量筛选](shipment_cells.py)。

```sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements.txt
python3 -B labs/h3-shipment-neighborhood/verify.py
cd labs/h3-shipment-neighborhood
python3 -B - <<'END_LOCAL'
from shipment_cells import Shipment, complete_radius
rows = [Shipment("edge", (31.2359119, 121.4688244))]
print(complete_radius(rows, (31.2302, 121.47), 0.65))
END_LOCAL
```

2026-12-27，macOS 26.5 arm64、Python 3.13.7、H3 Python 4.5.1、Core 4.5.0。两轮各四项通过，含原有五笔分桶、零半径、等距排序、边界包含、重复记录、异常批次和修正重试。以下为测试关键输出，单独调用仅返回 edge。

```text
grid steps=2; one ring misses edge; full scan=A,B,edge (0.644895 km)
invalid batches=8 rejected; corrected retry=A
```

未接真实订单、地图和派单系统。[H3 Python 4.5.1 实现](https://raw.githubusercontent.com/uber/h3-py/v4.5.1/src/h3/api/basic_int/__init__.py)

<a id="batch-claim"></a>

## 合单被抢或领取响应丢失时怎样恢复？

[派单服务](../../docs/scenarios/shipment-dispatch-radius.md#batch-claim)用 [dispatch.py](dispatch.py) 中的 SCHEMA 初始化空库。示例限单仓，固定仓库坐标和 0.65 公里半径。pending 保存运单、坐标、版本与领取请求号。receipt 保存请求号、配送员和排序后的运单版本清单，成功后保持不变。不要复用运单号或请求号。

每个请求独立打开连接，设置 isolation_level=None、timeout=4 和 PRAGMA foreign_keys=ON。先用 candidates 查询，用户确认后再用 claim 开短事务。BEGIN IMMEDIATE 期间不等待用户或调用外部接口。锁忙时退避限次重试，提交结果不明时重新连接，原样重试。请求号冲突交人工核查，不能自动换号掩盖冲突。

从仓库根在独立虚拟环境运行[竞争脚本](verify_dispatch.py)，无需独立数据库服务。

```sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements.txt
python3 -B labs/h3-shipment-neighborhood/verify_dispatch.py
```

A 和 B 各选自己的单及公共单 Z。Z 距仓库约 645 米。双方读完后同时开始领取，先成功的一方拿走两单，另一方已写的第一单回滚。重新连接重放胜方请求。再变更剩余单版本，旧版和夹带远点的请求均失败。刷新后成功领走剩余一单，远点仍未分配。

```text
overlap: 1 winner, 2 assigned, losing batch rolled back; reopened replay
changed request, stale version and far point rejected; refreshed=1; receipts=2
```

2026-12-27，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、H3 Python 4.5.1、Core 4.5.0。两轮独立运行并另做 20 次临时库竞争，核对归属、回执数和外键。重开连接验证重放，未注入网络故障、断电或跨机竞争。

[SQLite 事务](https://sqlite.org/lang_transaction.html) · [上游锁测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/lock.test) · [Python 连接](https://docs.python.org/3.13/library/sqlite3.html)

<a id="batch-release"></a>

## 取货前整批退回，后来的人能否安全再领？

沿用[整批领取](#batch-claim)的连接配置。按[退回场景](../../docs/scenarios/shipment-dispatch-radius.md#batch-release)在退回接口调用 [release(db, request, rider)](dispatch.py)，request 是原领取号。新库用 SCHEMA，当前 released 是 disposition 的只读视图。旧版 released 表需先核对并迁移历史退回数据，所有写入口同步升级。未验证旧库迁移，不要混用版本。两类回执都要保留，禁止回收请求号。

在仓库根目录的独立虚拟环境运行[验证脚本](verify_release.py)。脚本使用临时 SQLite 文件，复用 [connect](verify_dispatch.py)。

```sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements.txt
python3 -B labs/h3-shipment-neighborhood/verify_release.py
```

先让 Lin 领 A、B。人为改变 B 版本后退回失败，A 的更新也回滚。仅在测试中还原夹具，再让两个连接同时退回同批。用 candidates 核对两单版本均从 1 到 2，Wu 用旧列表失败，刷新后再领。重开连接重放 Lin 的两个请求，用 `SELECT id, version, claimed_by FROM pending ORDER BY id` 核对两行仍为版本 2、领取号 second。receipt 有两条，released 只有 first。

```text
wrong rider and unknown request rejected; version conflict kept both assigned
two releases, one version bump per shipment; stale selection rejected
old claim=released; late return kept second owner on A and B; receipts=2
```

2026-12-28，macOS 26.5 arm64、Python 3.13.7、H3 Python 4.5.1、Core 4.5.0 与 SQLite 3.50.4。独立运行两轮，另回归距离与重叠领取。锁忙时限次退避再试。测试以重新连接代替回复丢失，未注入断网或断电，未接真实取货与身份系统。

[SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [H3 距离接口](https://h3geo.org/docs/api/misc/)

<a id="pickup"></a>

## 同一批运单同时确认取货和退回，会重新放回候选池吗？

在[合单交接](../../docs/scenarios/shipment-dispatch-radius.md#pickup)时使用 [pickup 与 release](dispatch.py)。沿用[领取连接配置](#batch-claim)，以 SCHEMA 初始化新库。两条路径都先用 BEGIN IMMEDIATE 取得写权限。disposition 以领取号作主键，整批只有一个结果。领取号不可回收。

从仓库根目录的独立虚拟环境运行[验证脚本](verify_pickup.py)。

```sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements.txt
python3 -B labs/h3-shipment-neighborhood/verify_pickup.py
```

两单 A、B 起初均为版本 1，归 batch。测试重连后执行 `SELECT * FROM disposition`，再核对 [owners](verify_release.py) 和 H3 候选结果。

| 先提交 | 终态与业务核对 |
| --- | --- |
| 取货确认 | picked_up。两单继续归 batch，候选为空，退回报 Unavailable。首次 pickup 返回 picked_up，重复返回 already_picked_up。原 claim 重放只报告 picked_up。 |
| 退回 | released。候选为 A、B 各版本 2，新人领取后归 next。旧 pickup 报 Unavailable，不动新归属。 |

锁忙时限次退避。确认结果未知时用原身份及原领取明细重放 claim 查询已知成功的领取，不能用新号重新交货。若不知道原领取是否成功，不要用有写入能力的 claim 做只读查询，应在鉴权后查 receipt 与 disposition。

```text
wrong rider and changed second shipment blocked; no terminal receipt
duplicate pickup acknowledged once; late pickup kept new owner after return
12 pickup vs return races; one terminal receipt each; no split batches
```

2026-12-28，macOS 26.5 arm64，Python 3.13.7，SQLite 3.50.4，H3 Python 4.5.1、Core 4.5.0。两轮各 12 次双连接竞争，不假设胜方顺序。另固定验证已退回后换人和重复取货后的迟到退回。距离、领取和退回脚本回归通过。未接仓库设备，未验证实物只交付一次。参考[写锁与事务](https://www.sqlite.org/lang_transaction.html)。

<a id="radius-index"></a>
## 大批运单反复查半径，怎样少算距离又避免邻格漏单？

[配送合单](../../docs/scenarios/shipment-dispatch-radius.md#radius-index)要反复查询同一批待配送点，且快照能装入内存时，在预览服务复用 [RadiusIndex](radius_index.py)。只查一次或频繁换批时先用[全量计算](shipment_cells.py)。索引需要额外内存和建树时间，半径大时也可能退化为全量。

~~~python
from radius_index import RadiusIndex
from shipment_cells import Shipment

snapshot = [Shipment("across", (0, -179.999)), Shipment("outside", (0, 179.99312))]
index = RadiusIndex(snapshot)
print(index.query((0, 179.999), 0.65))  # 只留下 across，距离单位为公里
~~~

- 建树前按运单号去重，同号异址拒绝整批。按纬度、经度传入角度值，转成单位球三维坐标，让跨线和近极地区域仍能按直线距离查邻居。
- 单位球弦长不超过对应的圆心角。H3 使用约 6371.007 公里的球半径，索引取更宽的 `radius_km / 6300 + 1e-12`，额外余量用于浮点舍入。cKDTree 的 eps 设为零。半径达到 12600 公里直接遍历全量。最终始终用 H3 未舍入距离判断，等于上限也入选。同距按运单号排序。不要直接派发 candidates 的结果。
- 以批次版本隔离索引，构建成功后再发布。失败时保留旧对象供旧批次重试，新批次可回退到相同输入的全量计算。预览重试不写领取记录。多写者需要另做版本裁决，领取冲突按[整批领取](#batch-claim)重新选单。

在仓库根的独立 Python 3.13 环境中执行[对照测试](verify_index.py)。仅索引方案需要[额外依赖](requirements-index.txt)。

~~~sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements-index.txt
python3 -B labs/h3-shipment-neighborhood/verify_index.py
python3 -B labs/h3-shipment-neighborhood/verify.py
~~~

2026-12-29，macOS 26.5 arm64、Python 3.13.7。两轮固定种子的合成快照均输出

~~~text
scipy 1.15.3 numpy 2.2.6 h3 {'c': '4.5.0', 'python': '4.5.1'}
unique=50006 full_matches=7 candidates=4 kept=A,B,across
pole=hit boundary=in below=out conflict=old_snapshot_preserved
~~~

7 组查询分别覆盖跨线、近极点、邻格外的 edge、恰在边界、半径调低一个浮点间隔、零半径及大范围回退。按完整有序列表比对编号和距离。4 个候选只对应跨线那一次查询，其中 outside 被复核剔除。另验空批和重复编号冲突。未测耗时收益、路网距离或跨节点一致性。

[SciPy 查询示例](https://docs.scipy.org/doc/scipy-1.15.3/reference/generated/scipy.spatial.cKDTree.query_ball_point.html) · [官方树测试](https://raw.githubusercontent.com/scipy/scipy/v1.15.3/scipy/spatial/tests/test_kdtree.py) · [H3 球半径](https://raw.githubusercontent.com/uber/h3/v4.5.0/src/h3lib/include/constants.h) · [H3 距离实现](https://raw.githubusercontent.com/uber/h3/v4.5.0/src/h3lib/lib/latLng.c)

<a id="radius-changes"></a>
## 改址、领取和退回后如何刷新配送预览？

**解决什么业务问题？** 650 米范围内的 A 改远，B 已被领取，原来在范围外的 outside 改近，另有新单 new。静态结果既有多余项又有缺项。要求按每批最终状态查全，旧批仍可复查。

**建议怎么使用？** 在每仓串行的快照发布器中使用 [DispatchSnapshot](radius_index.py)。上游提供连续版本及每单在该批的最终处置。先从完整待配送清单建树，更新成功才替换引用。查询方取一次快照并返回该版本号。示例片段沿用 [check_updates](verify_index.py) 的 rows 和 center。

```python
current = DispatchSnapshot(40, rows)
changes = [Shipment("A", (0, 170)), Shipment("outside", center),
           Shipment("new", (0, -179.999))]
current = current.advance(41, upserts=changes, removed=["B"])
near = current.query(center, 0.65)
```

- SciPy 从原树取候选，凡有变更的编号先排除，再合入变更中仍待送的最新坐标。H3 按未舍入距离筛选、排序。每批复制累计变更表，每次查询也要扫描该表。变更多时调用 `current = current.compact()` 重建树，保留最近批的重放依据。
- 最近增量批同内容换序重发返回原对象。旧批、断档、同版异内容、非法坐标或同单增删冲突时停止发布。缺批按序补齐，无法确认时重取全量。初始快照没有上一批明细，不能据此判断同版重发。连续编号也无法发现批内漏行。
- 领取、退回交易提交后再生成变更。单次查询或小清单可直接全量计算。多发布者需另做协调，不能用本地版本号替代数据库领取条件。

从仓库根在独立 Python 环境运行：

```sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements-index.txt
python3 -B labs/h3-shipment-neighborhood/verify_index.py
```

2026-12-31，macOS 26.5 arm64、Python 3.13.7、SciPy 1.15.3、NumPy 2.2.6、H3 Python 4.5.1、Core 4.5.0。初始去重后 50,006 单。两轮关键输出相同：

```text
v40=A,B,across v41=outside,across,new v42=A,B,outside,across
updates: 2 batches x 7 full comparisons, 6 rejected, replay and compaction OK
```

第 42 批 A 改回、B 退回、new 移除。每批 7 组查询均与全量编号顺序和距离相同，包括跨日期变更线、极点附近和半径边界。另验重建前后一致及旧快照不变。变更为合成输入，未验证真实订阅、跨节点发布、领取链路联调或性能收益。参考 [SciPy 半径查询](https://docs.scipy.org/doc/scipy-1.15.3/reference/generated/scipy.spatial.cKDTree.query_ball_point.html)及 [H3 球面距离](https://github.com/uber/h3/blob/v4.5.0/src/h3lib/lib/latLng.c)。

<a id="preview-claim"></a>
## 运单坐标没变领取版本已过期，如何防止旧列表误领？

**解决什么业务问题？** 骑手漏看一次领取和退回，附近列表的距离和顺序完全相同。按旧版本提交必须整批失败，不能留下部分归属或成功回执。

**建议怎么使用？** 单仓、内存可容纳待送清单时，在列表服务用 [DispatchPreview](dispatch_preview.py)。沿用 [dispatch.py](dispatch.py) 的 SCHEMA、固定仓库和 650 米半径。使用启用外键、isolation_level=None 的空闲连接。地址修改和退回都必须在写事务中递增逐单版本，编号不可重用或重置版本。

```python
from dispatch_preview import DispatchPreview
from dispatch import claim

view = DispatchPreview(db)
shown = view.offer()
# 示例选第一单。服务端按原展示记录取回所选编号与版本。
if shown:
    result = claim(db, request_id, authenticated_rider, shown[:1])
view = DispatchPreview(db, view)
```

每次刷新用一次 SELECT 读取未领行，和前一份比较，仅增删或移动的点更新 SciPy 索引，H3 复核距离。同址退回也更新选择版本。索引批号只在本地递增，不能提交给 claim。变更积累过多可省略第二个参数重建。一次性查询可直接用 candidates 全量计算。

- [领取事务](https://www.sqlite.org/lang_transaction.html)重查位置并按版本和未领状态更新。Unavailable 时刷新、重新选择并用新请求号。回复丢失则用原请求号、原骑手和原选择重试，不能偷偷换成新版本。
- 从仓库根在独立 Python 环境执行[双连接测试](verify_preview.py)，临时文件库退出即删。

```sh
python3 -m pip install -r labs/h3-shipment-neighborhood/requirements-index.txt
python3 -B labs/h3-shipment-neighborhood/verify_preview.py
```

2026-12-31，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、NumPy 2.2.6、SciPy 1.15.3、H3 Python 4.5.1 / Core 4.5.0。两次输出一致：

```text
return B:1->2 same point, stale batch rejected, A free
move out/in B:3->4, four conflicts rolled back, A:1+B:4 claimed, replay OK
SQLite 3.50.4
```

B 被占、原址退回、移出、移回四次旧请求均无回执。刷新后 A 与 B 归同一新请求，重试返回 replay，待领列表为空。测试按固定顺序交错两个连接，未验跨节点同步、客户端防篡改或吞吐量。
