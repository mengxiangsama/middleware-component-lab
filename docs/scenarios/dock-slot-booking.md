# 卸货月台怎样防止超约，改约失败还能保住原位？

**解决什么业务问题？** 两辆车都查到同一座月台空闲。第一辆要用 10:00–11:00，第二辆要用 10:45–11:15。单车位月台在重叠时段只能接一辆。多车共享的月台则要确认整个时段都有余量，避免拒绝仍能接下的预约。改约没有成功时原时段仍有效，迟到的取消请求也不能把改好的时段释放。

**建议怎么使用？** 先确认时长、起点粒度、清场时间和每座月台能否同时接多辆车。容量为一、时长可变时，让 PostgreSQL 对有效预约做区间排他检查。多辆车共享、位置可互换时，按同时在场的峰值判断。要求整段固定位置或宽车占相邻两位时，按实际布局分配。查空位只辅助选时间，保存时由数据库决定能否占用。

| 预约方式 | 方案与取舍 | 覆盖范围 |
| --- | --- | --- |
| 当地时间输入先转换 | [Python zoneinfo 建约前校验](#dock-local-time) | 回拨要求选择偏移、跳时拒绝；不代替数据库冲突检查 |
| 已确认预约遇到时区政策变化 | [两版规则复核](#zone-upgrade)、[司机选择校验](#zone-choice)与[改约写入](#zone-move) | 区分显示变化与重新占位，需保存原规则版本 |
| 司机分别选当地起点和终点，单车位实际建约或改约 | [Python 逐端校验与 PostgreSQL 事务](#local-booking)，重复时刻分别选偏移 | [实测两个 01:30、跨回拨撞期与改约回滚](../../labs/postgres-dock-slot-exclusion/README.md#local-booking) |
| Java 收到当地时间、地区和偏移 | [在改约写入前校验三者一致](#jdk-dock-zone-offset) | 拒绝自动归一化，两个回拨小时分别转 UTC；未联调数据库 |
| 新预约可接受多台，首选满了再看备选 | [按司机偏好选台](#preferred-docks)，锁定顺序与选择顺序分开 | [检修、并发和初次选台回执](../../labs/postgres-dock-slot-exclusion/README.md#preferred-docks) |
| 已约的车换到指定月台，时段和车宽不变 | [保留原单跨台改派](#bay-transfer)，锁两台后检查目标台整段位置 | [撞检修保位、调回后拦旧取消](../../labs/postgres-dock-slot-exclusion/README.md#bay-transfer) |
| 整段固定单车位或相邻两位 | [按核准布局选位](#fixed-bays)，同月台串行复查，只使用事先登记的组合 | [实测跨时段缺连续位置、过道、抢位和回执](../../labs/postgres-dock-slot-exclusion/README.md#fixed-bays) |
| 多车共享固定容量，起止时间可变 | [锁月台后查区间峰值](#shared-capacity)，位置可互换。同一月台的容量复核需串行 | [实测争抢最后一个名额、跨台改约、超时重试](../../labs/postgres-dock-slot-exclusion/README.md#shared-capacity) |
| 检修时暂时停用部分名额 | [提前排定检修窗口](#maintenance-window)，同一月台内车辆和检修共享一个容量上限，需审批和维护计划 | [实测跨段申请、边界交接、调容竞争与恢复](../../labs/postgres-dock-slot-exclusion/README.md#maintenance-window) |
| 指定编号检修，车辆必须全程固定位置 | [工单占用指定位置](#bay-maintenance)，检修和车辆按同一布局检查。需停用旧写入端 | [实测宽车避让、检修改期和并发撤销](../../labs/postgres-dock-slot-exclusion/README.md#bay-maintenance) |
| 单车位，起止时间可变或清场时长不同 | [区间排他约束](../../labs/postgres-dock-slot-exclusion/schema.sql)按月台与时段共同判断。需要 `btree_gist`。清场时间要提前算入结束时间 | [并发预约与改约](../../labs/postgres-dock-slot-exclusion/verify_commands.py)，包含取消、回滚和同号重试 |
| 单车位满约后愿意候补 | [取消时按登记顺序自动补位](#waitlist)，跳过整段放不下的车 | [新车争位、撤候补和等锁过期](../../labs/postgres-dock-slot-exclusion/README.md#waitlist) |
| 同月台两辆已预约车辆都要换给对方 | [一个事务交换两笔](#atomic-swap)，只在交换时延后检查 | [先改一辆会撞期、两辆原子交换](../../labs/postgres-dock-slot-exclusion/README.md#atomic-swap) |
| 单车位，每车只占一个 UTC 整点开始的小时 | [整点校验和部分唯一索引](../../labs/postgres-dock-slot-exclusion/fixed_hour.sql)，无需扩展。限制更强，不能覆盖任意时长 | [顺序写入对照](../../labs/postgres-dock-slot-exclusion/verify.py)，含跨时区重复和取消复用。未验证并发改约 |

<a id="booking-changes"></a>

## 单车位怎样接入预约服务

1. 用稳定的月台编号和预约号，带时区偏移提交起止时间。区间为左闭右开，两辆车可以在 11:00 交接。只限制开始时间唯一会漏掉不同起点的重叠。
2. 在[写入入口](../../labs/postgres-dock-slot-exclusion/booking.py)用独立连接调用 `apply`。新约用版本 0，改约与取消带查询时看到的版本。改约直接更新原行，撞期时回滚到保存点并保留原时段。取消只改变当前有效版本，提交后时段才释放。
3. 提交结果不明，用原请求号和原参数重试。旧回执说明当时的结果。查当前占用要看 `dock_slot` 中未取消的行。旧版修改返回 `STALE`，同号改参返回 `KEY_CONFLICT`。想重试曾被拒绝的时段，重新查空位并换新请求号。死锁或序列化失败需有界重试整个事务。

macOS arm64 或 Linux x86_64、非 root、Python 3.10+、pip、curl、unzip 与支持 xz 的 tar。在仓库根运行以下命令。它会启动临时 PostgreSQL，运行单车位、共享容量、即时调容、固定车位、时段交换、分时检修和指定位置检修示例，再退出清理。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

**2026-12-17 实测**　macOS arm64、PostgreSQL 17.8、psycopg 3.3.2，任意时长方案使用 btree_gist 1.7。两种单车位方案的[接入与核对命令](../../labs/postgres-dock-slot-exclusion/README.md)及[验证记录](../../labs/postgres-dock-slot-exclusion/README.md#dock-evidence)分别列明。自由时段争抢时，先占者提交则等待者被拒，先占者回滚则等待者成功。最后五份预约中只有 B、D、F 仍有效。以上两种单车位方案未接入实际门禁、车辆、跨库派车或多车容量管理，见[待办](backlog.md)。

两个班组同时停运，要求至少留一座月台接单时，约束跨越多行，另看 [Serializable 全事务重试](../../labs/postgres-last-dock-serializable/README.md)和[并发对照](../../labs/postgres-last-dock-serializable/verify.py)。2026-12-17 在同版本隔离实例单独复跑，Repeatable Read 下两次停运均提交，Serializable 下一个事务收到 `40001`，重读后保留一座。未与预约接口联调。

<a id="waitlist"></a>

## 月台满了，原车取消后怎样优先安排候补车？

**解决什么业务问题？** 东月台只有一个卸货位。10:00–12:00 的预约取消了，12:00–13:00 仍有车。候补第一辆要用 11:30–12:30，仍然撞期。后面两辆分别要 10:00–11:00、11:00–12:00，正好能接力卸货。新来的整段申请不能抢在它们前面。

**建议怎么使用？** 司机明确同意自动转正、允许跳过当下放不下的车时，在取消事务里按登记顺序逐笔补位。刚转正的车立即占位，后面车辆按剩余空档判断。若不接受自动转正，沿用[满位即拒绝](#booking-changes)，让司机再选时段。可以立刻换台的看[首次预约按偏好选台](#preferred-docks)。两张已生效预约对调时间看[同台交换](#swap-receipt)。

1. 在支持候补的预约入口使用[独立表与区间排他约束](../../labs/postgres-dock-slot-exclusion/waitlist.sql)和 [apply_waitlist](../../labs/postgres-dock-slot-exclusion/waitlist.py)。服务负责核实司机、月台和授权，PostgreSQL 锁定该月台后再检查时段。只允许一个入口管理同一资源。
2. 取消、自动补位、请求回执一起提交。先撤候补则跳过该车，先转正则旧退出请求返回 `STALE`。等锁跨过起点的候补失效。锁超时或回执写失败都不释放原位，原号原参数重试。重放返回历史结果，放行前另查当前状态和版本。
3. 整个队列在月台锁内逐项核对，适合短队列。优先保证较早登记且能放下的申请，长单可能长期等待。仅适用于单车位，不保证安排最多车辆。[站内提醒](#promotion-inbox)可与补位一起提交。二次确认、短信送达、改期保留顺位、跨台候补或多车共享需另外设计。

在仓库根运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`，见[依赖、调用、回执和现状核对 SQL](../../labs/postgres-dock-slot-exclusion/README.md#waitlist)及[并发测试](../../labs/postgres-dock-slot-exclusion/verify_waitlist.py)。2026-12-22，macOS 26.5 arm64，Python 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。真实多连接验证取消回滚保住原位、提交后 B 和 D 先于新车获位、24 种登记顺序、退出竞争和到期跨锁。原申请回执仍是 `WAITING v1`，B 转正后为 `BOOKED v2`，再取消为 `CANCELLED v3`。合成预约，未接真实门禁。

<a id="shared-capacity"></a>
## 月台能同时卸几辆车，跨两个时段还能约吗？

**解决什么业务问题？** 东月台能同时接两辆。A 用 10:00–11:00，B 用 11:00–12:00。C 想约 10:30–11:30，虽然碰到两张预约，但任一时刻最多两车，应该接单。此时再来一张 10:15–11:45，首尾都有空，唯独中间会到三车，必须拒绝。

**建议怎么使用？** 如果每车占一份、位置可互换、容量固定，用[共享月台规则](../../labs/postgres-dock-slot-exclusion/shared.sql)按同一时刻的最高占用验收。同一月台的预约要依次复核，即使时段不同也可能等锁。若必须指定固定车位，可把车位号当作单容量资源，沿用[区间排他](#booking-changes)。需要自动选位时看[按布局分配](#fixed-bays)。共享容量的候补仍需实现，单车位看[取消后补位](#waitlist)。

1. 在新测试库依次执行 [schema.sql](../../labs/postgres-dock-slot-exclusion/schema.sql) 和 [shared.sql](../../labs/postgres-dock-slot-exclusion/shared.sql)。先初始化各月台的容量。预约服务只用 `search_path=shared`、`READ COMMITTED` 的专用连接调用 [apply](../../labs/postgres-dock-slot-exclusion/booking.py)。两套表的占用和回执彼此独立，同一业务范围只能选一套。
2. PostgreSQL 写完预约行，在提交前按编号依次锁住涉及的月台容量行。等锁结束后另查与新时段相交的有效预约，截取相交部分，在同一时刻合并进出车辆，再计算峰值。超限则退回保存点，原位和版本不变，外层只提交 `OCCUPIED` 回执。
3. 提交结果不明时原号原参重试。收到满位回执后，即使后来有空，原号仍返回拒绝。重新申请需换请求号。等锁超时 `55P03` 则回滚整笔事务，按原号有限重试。取消成功才释放，跨台改约成功才换位。旧版本的取消不能释放新位。

在仓库根运行下方命令，依赖同上。看[接入示例、状态查询和关键输出](../../labs/postgres-dock-slot-exclusion/README.md#shared-capacity)。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

2026-12-17 在 macOS arm64 用 PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2 [实测共享容量](../../labs/postgres-dock-slot-exclusion/verify_shared.py)。无锁对照在两个名额里订进三辆。南月台已有两辆，两车争第三个名额时只有一辆成功。先占者回滚则等待者成功。最终东、南、西月台最高占用分别为 2、3、1。另核对 78 个预约区间和[真实锁等待](../../labs/postgres-dock-slot-exclusion/verify_commands.py)。合成预约，未接实际车辆、跨库派车或生产排队系统。在线变更容量会被示例拒绝。

<a id="capacity-resize"></a>

## 容量从 2 降到 1，会不会把已经约好的车挤掉？

**不要靠运营页面上一次查到的空位。** 若要立即降容，让修改容量和预约更新使用同一月台锁；按锁后未结束预约的峰值判断，超了拒降，不取消车辆。预约晚到时以新容量判断。可以停写就用更简单的[固定容量](#shared-capacity)；预约一个起止明确的停用时段看[分时检修](#maintenance-window)，多月台统一调容待验证。

[运行与接入](../../labs/postgres-dock-slot-exclusion/README.md#capacity-resize) · [DDL](../../labs/postgres-dock-slot-exclusion/capacity-change.sql) · [修订、回执与重试代码](../../labs/postgres-dock-slot-exclusion/capacity_change.py) · [真实锁等待和边界测试](../../labs/postgres-dock-slot-exclusion/verify_capacity_change.py)。PostgreSQL 17.8 在云端验证预约或降容谁先提交谁先生效、降容回滚、已结束不阻拦但在用区间仍计、旧修订与超时重试。单库合成预约，无真实门禁。

<a id="maintenance-window"></a>

## 明天只检修中午一小时，跨过午间的车还能约吗？

**解决什么业务问题？** 3 个共享名额已有一辆从 11 点停到 14 点。12 点到 13 点检修占两位。第二辆 11:30 到场时还有空位，但停到 13:30 就会在午间超额。既有预约也要能挡住后来提交的冲突检修。

**建议怎么使用？** 车辆可以互换位置、检修停用数明确时，用[带起止时间的检修计划](../../labs/postgres-dock-slot-exclusion/maintenance.sql)。每一时刻的车辆数加检修占位数不能超过基础容量。若基础容量从现在起调整，用[即时调容](#capacity-resize)并计入未结束的检修。要停用特定物理位置时，使用[按编号检修与固定车位分配](#bay-maintenance)。

1. 使用同一版 [共享容量结构](../../labs/postgres-dock-slot-exclusion/shared.sql)与扩展，在调度审批后调用 [plan](../../labs/postgres-dock-slot-exclusion/maintenance.py)。司机端继续调用 [apply](../../labs/postgres-dock-slot-exclusion/booking.py)。检修申请和车辆都锁月台行，等锁后重新核算峰值，时段按左闭右开交接。检修占用固定名额，基础容量增加时可用数也会增加。
2. 超额返回 `OCCUPIED`，改期或加量被拒保留原计划。取消要带当前修订。提交结果未知或锁超时，回滚未决事务后按原号原参限次重试。同号改量会冲突，想在拒绝后重新申请应换新请求号。用 `shared.dock_load` 查指定时间的总占用，用业务表核对当前修订。
3. 参照[依赖、调用片段与核账 SQL](../../labs/postgres-dock-slot-exclusion/README.md#maintenance-window)。在仓库根执行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。需要 macOS arm64 或 Linux x86_64 上的非 root 用户、Python 3.10+、pip、curl、unzip 与支持 xz 的 tar。

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[真实多连接验证](../../labs/postgres-dock-slot-exclusion/verify_maintenance.py)中，跨午间的第二辆被拒，刚好 12 点离场或 13 点进场可以预约。另验 108 次区间试写、预约与检修争位、回滚、即时降容和超时重试。单库合成预约，未接实际车辆、门禁或跨库派车，未验存量迁移。

<a id="fixed-bays"></a>

## 宽车要相邻两位，整段不能挪车，如何分配？

**解决什么业务问题？** 10:30–11:30 每一刻都能空出两个位置，但前半段只空 3、4，后半段只空 1、2。即使是普通车辆也没有一个固定位置能停全程。只空出过道两侧的 2、3 号位时，普通车可用，宽车仍不能约。

**建议怎么使用？** 在预约服务使用[固定车位布局](../../labs/postgres-dock-slot-exclusion/fixed-bays.sql)。由仓库事先核准单位置和相邻双位，PostgreSQL 在同一月台依次选取整段可用、起始编号最小的组合。比[共享容量](#shared-capacity)多了布局维护和位置检查，适合车位必须固定的业务。已经人工指定一个位置时，用[单车位区间排他](#booking-changes)即可。

- 在空测试库先执行 [schema.sql](../../labs/postgres-dock-slot-exclusion/schema.sql)，再加载固定布局。使用独立 `READ COMMITTED` 连接调用 [assign](../../labs/postgres-dock-slot-exclusion/bays.py)，复用[参数核对](../../labs/postgres-dock-slot-exclusion/booking.py)。按月台锁后重查，预约和回执同事务写入，排他约束防止两车同时占用同一个位置。
- 没有核准的组合返回 `NO_LAYOUT`，已有组合在申请时段都不可用返回 `OCCUPIED`。改约失败保留原位，成功可能换位。旧版本取消被拒。超时回滚后可原号有限重试。原回执记录当时的车位，放行前另查当前有效预约。同号改宽度拒绝，重新申请用新号。
- 依赖同上。见[布局、调用、核对命令和证据](../../labs/postgres-dock-slot-exclusion/README.md#fixed-bays)及[并发与 512 组对照](../../labs/postgres-dock-slot-exclusion/verify_bays.py)。在仓库根运行以下命令。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

2026-12-18，macOS arm64、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。256 种两小时占位组合中，单车能约 175 种，宽车能约 31 种。两个连接抢最后一对只成功一份，先占者回滚则等待者可接单。另核对[真实阻塞](../../labs/postgres-dock-slot-exclusion/verify_commands.py)、锁超时和原号回执。限合成数据、单库、同月台同宽改约。未验证在线改布局、跨台自动迁移、候补或真实门禁。

<a id="bay-maintenance"></a>
## 2 号卸货位检修，为什么还有两个空位却不能接宽车？

**建议怎么使用？** 先问停的是几个名额，还是特定设备。若只能停 2 号位，在[固定布局](#fixed-bays)上把车辆与工单记在同一张占位表。2 号停用后，原来可用的 1+2 和 3+4 只剩后一对。如果 3 号也停用，剩下的 1 和 4 只能分别接普通车。仅按数量停用、车辆位置可互换时，选[共享名额检修](#maintenance-window)，无需维护物理组合。

1. 在空库执行 [schema.sql](../../labs/postgres-dock-slot-exclusion/schema.sql) 和 [fixed-bays.sql](../../labs/postgres-dock-slot-exclusion/fixed-bays.sql)，登记单位置与核准组合。审批端调 [maintain](../../labs/postgres-dock-slot-exclusion/bays.py) 指定单位置，车辆端调同文件的 `assign`。复用[参数校验](../../labs/postgres-dock-slot-exclusion/booking.py)，按月台锁后复核整段。不同位置的请求也会等锁。
2. 先约到的车挡住冲突检修。延长检修失败保留原时段，缩短后仅释放尾段。对同一工单改期或取消都要核对类型、位置和当前版本。停用旧写入端，旧取消语句可能误放检修位。锁超时回滚或响应不明时按原请求号原参数重试。同号改位冲突，历史回执不能用于现场放行。
3. 从仓库根运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。见[依赖、调用和核账 SQL](../../labs/postgres-dock-slot-exclusion/README.md#bay-maintenance)、[启动脚本](../../labs/postgres-dock-slot-exclusion/verify.sh)、[检修测试](../../labs/postgres-dock-slot-exclusion/verify_bay_maintenance.py)和[锁等待观测](../../labs/postgres-dock-slot-exclusion/verify_commands.py)。

2026-12-19，macOS arm64、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。2 号检修时跨段宽车得到 3+4，11 点的车得到 1+2。延长一分钟被拒。实测五次阻塞、先占者回滚、锁超时重试和改期后的迟到取消。限单库固定布局，未验证整排工单原子撤销、自动挪车、旧系统在线升级或门禁联动。

<a id="preferred-docks"></a>
## 宽车首次预约，首选 B 满位时怎样自动选 A？

**解决什么业务问题？** 司机认可 B、A 两座月台，希望优先 B。宽车必须整段占同一对核准位置。两辆车同时抢 B，或者 B 中途只检修一分钟，也不能重复占位或让司机中途挪车。

**建议怎么使用？** 同库固定布局且备选很少时，首次预约一次提交有序名单。所有请求统一按月台编号顺序锁定，再按司机偏好查整段空位。这样能在同一事务里确定唯一结果，代价是备选忙时首选也可能等待。只接受一台用[单台选位](#fixed-bays)。已有预约要保住原位再换到指定台，走[跨台改派](#bay-transfer)。

- 预约入口在[固定布局](../../labs/postgres-dock-slot-exclusion/fixed-bays.sql)上增加[选台记录](../../labs/postgres-dock-slot-exclusion/choice.sql)，调用 [book_first](../../labs/postgres-dock-slot-exclusion/preferred.py)。占位、原请求回执和所选台同事务提交。同号换序拒绝，超时回滚后原参重试。已收到满位回执时，新申请另用请求号。重放查原台，现场查最新有效预约。
- 非 root、Python 3.10+、pip、curl、unzip、支持 xz 的 tar，仓库根运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。见[接入、查询和输出](../../labs/postgres-dock-slot-exclusion/README.md#preferred-docks)与[多连接验证](../../labs/postgres-dock-slot-exclusion/verify_preferred.py)。
- 2026-12-21，macOS arm64、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。B 检修一分钟则选 A，竞争者先占 B 后提交则等待者得 A，先占者回滚则等待者得 B。结果写入失败整笔回滚。未验证已约车辆批量迁移、候补补位或跨库调度。

<a id="bay-transfer"></a>

## 宽车临时换月台，换不过去能保住原来两个车位吗？

**建议保留原预约，目标台检查通过后直接改这笔预约。** 适用于同一数据库、时段和车宽不变、已指定新月台的调度。A 台的宽车原占 1+2，B 台的唯一组合 3+4 有一位在中间检修一分钟，整段都不能接这辆车。先撤 A 再订 B 会有两边都没位置的风险。只计车辆数的[共享月台](#shared-capacity)无法保证相邻位置；只在原台改时间用[固定车位改约](#fixed-bays)。

1. 调度服务确认车辆允许改派后，带请求号、预约号、当前版本、原台和目标台调用 [transfer](../../labs/postgres-dock-slot-exclusion/bays.py)。PostgreSQL 按固定顺序锁两台，等锁后复查预约，用[核准布局](../../labs/postgres-dock-slot-exclusion/fixed-bays.sql)避开其他车和检修。成功只改原行并升版，事务提交后才释放原位。
2. 目标没有核准组合或已占用都保留原位。回包丢失按原号原参重试，已拒绝后重新申请须换新号。两人同时改向不同目标，旧版本返回 `STALE`。就算又调回原台，最初的取消也不能释放新版本。司机按当前预约找车位，回执只能证明当次结果。
3. 在仓库根执行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。[接入、查询和输出](../../labs/postgres-dock-slot-exclusion/README.md#bay-transfer)与[并发断言](../../labs/postgres-dock-slot-exclusion/verify_transfer.py)覆盖原台再利用、改派回滚、检修抢位、同号重试及反向等锁。2026-12-20，macOS arm64、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。实测撞检修时保留 A 台版本 1，撤销检修后新号转入 B 台 3+4、版本 2。仅限合成预约，未联动门禁、自动选台或跨库迁移。

<a id="atomic-swap"></a>

## 同一月台两辆车已经占好时段，怎样一起交换？

**解决什么问题？** A 的 10 点和 B 的 11 点互换时，单独改 A 会撞上 B。先取消其中一辆会释放位置，不是安全的替代办法。

**建议怎么使用？** 同月台、单车位、两车都允许互换时，PostgreSQL 支持在一个事务中暂时推迟区间排他检查，提交前复核最终状态。先固定顺序锁两张预约、校验双方版本、换时段并加版本，然后立即检查。普通单车改期仍用[原方案](#booking-changes)，不需要延迟检查。

[运行命令与业务核对](../../labs/postgres-dock-slot-exclusion/README.md#atomic-swap) · [约束](../../labs/postgres-dock-slot-exclusion/swap.sql) · [调用](../../labs/postgres-dock-slot-exclusion/swap.py) · [真实并发验证](../../labs/postgres-dock-slot-exclusion/verify_swap.py)。实测 A 改 11 点、B 改 10 点，两张版本各加一；同时交换只成一次，最终仍撞期则全回滚。基础交换不返回可重放回执；需回查时用[带回执交换](#swap-receipt)。在线迁移未验证。

<a id="dock-local-time"></a>

## 司机填当地 02:30，但夏令时跳过了，能不能直接登记？

从可信仓库配置取 IANA 时区，在进入月台占位检查前先尝试 UTC 往返。洛杉矶 2026-03-08 02:30 不存在，不能移成 03:30；11-01 01:30 的两种偏移对应不同的 UTC 时段，必须选择。按实际经过 30 分钟计算 UTC 结束点，保留原偏移用于展示。这份 Python 示例只验证时间解析。起止分别输入并写入单车位时，见[数据库联调](#local-booking)。

[接入和复现](../../labs/zoneinfo-dock-local-time/README.md) · [转换函数](../../labs/zoneinfo-dock-local-time/booking_time.py) · [测试](../../labs/zoneinfo-dock-local-time/test_booking_time.py)

<a id="zone-upgrade"></a>

## 仓库时区规则升级，原订九点变十点，能直接挪回去吗？

**保留已确认的 UTC 占用，先核对双方约定。** 亚松森仓的一辆车原订 09:00，实际占用 13:00 至 14:00 UTC。新版规则下原时段显示 10:00 到 11:00。若照抄九点重新解析，车会提前到 12:00 UTC，与上一辆车撞期。约定绝对时刻时更新展示并提醒司机，约定当地钟点时先征求确认，再走[改约事务](#booking-changes)。不能直接覆盖原预约。

在切换时区数据前，用[两版规则检查回执](../../labs/zoneinfo-dock-local-time/rule_change.py)，同时核对开始和结束。新建预约仍走[当地时间校验](#dock-local-time)。[命令和判读](../../labs/zoneinfo-dock-local-time/README.md#zone-upgrade) · [可运行示例](../../labs/zoneinfo-dock-local-time/verify_upgrade.py)。2026-12-23，macOS arm64、Python 3.13.7、IANA 2024b 和 2025a，三种进程时区均复现提前撞期、仅结束变化和回滚后零或两个候选。只读复核，未联调数据库改约和通知。

<a id="local-booking"></a>
## 司机预约从第一个 01:30 到第二个 01:30，能给另一个司机同时排车吗？

**先问起止是否分别选择、月台是不是单车位。** 洛杉矶仓在 2026-11-01 回拨。01:30−07:00 至 01:30−08:00 实际占用 08:30–09:30 UTC。中途另一辆车不能进入，09:30 UTC 正好交接可以。若只填起点和固定分钟数，用[固定时长解析](#dock-local-time)。位置可互换且容量大于一时，另看[峰值判定](#shared-capacity)。

- **接入**　用受信月台配置确定地区。Python 的 [resolve](../../labs/zoneinfo-dock-local-time/booking_time.py) 分别核对起点和终点。跳过的时刻拒绝，重复时刻要选偏移。[apply_local](../../labs/postgres-dock-slot-exclusion/booking.py) 按 UTC 比先后，用 PostgreSQL [排他约束](../../labs/postgres-dock-slot-exclusion/schema.sql) 防止撞期。回执同时保存两端的当地时刻和偏移。
- **恢复**　时间无效时没有占位或回执。撞期会保留原位与拒绝回执。响应不明时按原入口、原参数重试，或[查历史申请和当前时段](../../labs/postgres-dock-slot-exclusion/local_receipt.sql)。换偏移不能复用已经受理的请求号。改约后迟到的旧版取消不能释放新位。
- **复现**　需要 Python 3.11+、IANA 数据和[临时数据库脚本依赖](../../labs/postgres-dock-slot-exclusion/README.md#local-booking)。仓库根运行 `TZ=UTC sh labs/postgres-dock-slot-exclusion/verify.sh --local-time`。核对[真实写入与抢位断言](../../labs/postgres-dock-slot-exclusion/verify_local.py)中 `tz-a` 最初申请 08:15 UTC，后来改到 09:15 UTC，旧位由 C 接手。
- **证据**　2026-12-21，macOS arm64、Python 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。两个进程时区下实测单车位预约，最终 6 张有效单合计 200 分钟。未验证真实派车、多车位或 Java 入库。

<a id="jdk-dock-zone-offset"></a>

## Java 接到了地区和偏移，解析成功就能改约吗？

不能。客户端填洛杉矶冬季 10:00，却传 −07:00；直接解析可成功并显示当地 09:00。先从已解析字段保留请求的墙钟和偏移，再用月台配置的地区做 `ZonedDateTime.ofStrict`。起止均合法后才提交占位，回拨时相同当地钟点仍可对应相隔一小时的两端。

[JDK 接入、命令与输出](../../labs/jdk-zoned-dock-booking/README.md) · [运行断言](../../labs/jdk-zoned-dock-booking/Verify.java)。这是 Java 请求转换独立例程，不把内存变更当成预约事务。Python 入口见[当地时间预约](#dock-local-time)。

<a id="swap-receipt"></a>
## 两车已经换了时段，但原请求没拿到回执，重发会不会再换一次？

**建议把同一请求号和两张预约的最终结果一起提交。** [直接交换](#atomic-swap)适合只需要同步执行结果的场合，但第一次响应丢失时不能把过期错误当成失败。调度适配器保存原请求号，重试使用原来的两个版本，不重新读当前版本再发一次交换。

接入 [swap_with_receipt](../../labs/postgres-dock-slot-exclusion/swap.py)，使用 [排他约束与回执表](../../labs/postgres-dock-slot-exclusion/swap.sql)。PostgreSQL 先锁请求号，再顺序锁两张预约；同内容等待后读原回执，同号改内容拒绝。回执写不成时两张预约都还在原位置。独立的通知或门禁仍需另外核验。

运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`，见[依赖和结果](../../labs/postgres-dock-slot-exclusion/README.md#swap-receipt)与[真实多连接验证](../../labs/postgres-dock-slot-exclusion/verify_swap_receipt.py)。2026-12-22 PostgreSQL 17.8 验证反序重放只交换一次，之后再换到 v3 时首单回查仍得 v2 两张预约的时段。未验证真实外部派车、跨台、旧库迁移或回执归档。

<a id="zone-choice"></a>

## 时区换版后，司机在旧页面上确认改约怎么办？

**先复查预约和时区规则是否仍与展示时一致。** 车队约定绝对时刻时保留原占用，只更新提示。若约定当地钟点，司机确认前展示原占用的新当地起止、原钟点可选偏移和相应 UTC 区间。页面过期就重新展示，不能替司机沿用旧选择。

在[两版复核](#zone-upgrade)和[改约事务](#booking-changes)之间接入 [plan](../../labs/zoneinfo-dock-local-time/rule_change.py)。它只为固定实际时长生成候选。亚松森仓原约 13:00 UTC，保留当地九点会改到 12:00 UTC，上一车可能还在卸货。提交时仍要核对预约版本与容量，冲突保留原位。

[选择用例](../../labs/zoneinfo-dock-local-time/verify_choice.py) · [命令与输出](../../labs/zoneinfo-dock-local-time/README.md#zone-choice)。2026-12-27，Python 3.13.7，IANA 2024b 与 2025a。已测旧页面对应的快照失效、回拨选择和跳时拒绝。未接司机客户端、通知或数据库。

<a id="zone-move"></a>

## 司机坚持原来的当地九点，时区换版后改约撞期，原位还在吗？

**保留原位，改约只做一次带版本的区间更新。** 亚松森仓九点从 13:00 UTC 提前到 12:00 UTC。上一辆车仍占用 12:00 至 13:00，若先取消再抢位，司机可能两个时段都拿不到。约定绝对时刻的车无需移位。只有司机确认维持当地钟点，才把[校验后的区间](../../labs/zoneinfo-dock-local-time/rule_change.py)交给[改约事务](../../labs/postgres-dock-slot-exclusion/booking.py)。

单车位用 PostgreSQL 排他约束拒绝重叠。撞期后原位和版本不变。对方离开后，重试旧请求仍返回原结果，重新取得司机确认后用新请求号。若调度已提交新版本，旧确认返回 STALE，重读当前安排再通知司机。多车共享不能照用单车位约束。

[联调脚本](../../labs/postgres-dock-slot-exclusion/verify_rule_change.py) · [运行与核对](../../labs/postgres-dock-slot-exclusion/README.md#zone-move)。2026-12-27，PostgreSQL 17.8、Python 3.13.7、IANA 2024b 和 2025a，已验证撞期、重试、重新确认成功和真实锁等待。未接司机端或通知。

<a id="promotion-inbox"></a>
## 月台候补转正漏通知，司机重连怎样找回？

**解决什么业务问题？** 原车取消后两辆车自动补位。历史申请回执仍写着等待中，司机断线后可能不知道已经约上。已取消的预约也不该继续提示到场。

**建议怎么使用？** 单库、单车位、司机同意自动补位且会打开预约页时，用 [PostgreSQL 提醒表与未读视图](../../labs/postgres-dock-slot-exclusion/waitlist.sql) 和[补位与已读事务](../../labs/postgres-dock-slot-exclusion/waitlist.py)。只关心当前结果可直接查[预约状态](#waitlist)，省去已读记录。要求司机离线也及时知晓时，仍需外部投递和回执。

[运行、输出和接入边界](../../labs/postgres-dock-slot-exclusion/README.md#promotion-inbox) · [断线、取消和写失败测试](../../labs/postgres-dock-slot-exclusion/verify_waitlist.py)。2026-12-31 本机 PostgreSQL 17.8、psycopg 3.3.2 实测。仅站内未读状态，未验证短信或司机到场。
