# etcd：打包台换班后只向当前进程派新单

## 这个组件在项目中解决什么问题

7 号台的配额是每批 12 件，早班进程 A 在线时会登记接单地址。刷新地址或状态时若用不带租约的普通 PUT，会把在线键变成永久键；A 下线后，调度器还能查到它。换班时，迟到的 A 也不能把接班的 B 删掉。目标是在线注册跟随进程退出，配额继续保留。若旧进程已拿到任务，转到[计划换班与包裹写入](#station-handover)。

## 怎么使用

1. 已有 etcd 时，把持久配额放在 `/packing/config/station-7`，在线地址、就绪状态和进程标识放在 `/packing/live/station-7`。不要把两个生命周期的数据绑到同一租约。接单入口读取在线注册；不存在则不向该台分配新单。
2. 每个进程各领一个租约，首次注册用 `Version(key) = 0` 写入并附带自己的租约。真实进程应在运行期间续约，失去租约时停止接收新单。正式接入时地址和就绪状态应从本进程生成，不能信任任意调用方传来的身份。
3. 更新或显式下线时，在同一 Txn 中比较读到的 `ModRevision` **和本进程的 Lease ID**；更新必须再次附带原租约。两个条件的职责不同：防止覆盖并发编辑，也防止旧进程重读到新修订后误认为自己又有权限。
4. 换班由有权限的调度控制面操作。确认 B 已就绪，按 A 的旧修订和租约条件，把在线键绑定到 B 自己的租约；只有事务成功才确认切换。A 只撤销自己的租约，不直接删逻辑台号。发生超时先线性一致读在线键核对进程身份和租约，不盲目覆盖或认领。

最小运行方式：Python 3 标准库，官方 [etcd 3.6.8](https://github.com/etcd-io/etcd/releases/tag/v3.6.8) 可执行文件，从仓库根执行：

```sh
ETCD_BIN=/path/to/etcd python3 -B labs/etcd-packing-station-lease/verify.py
```

[可运行代码](verify.py)用官方 JSON 网关发 LeaseGrant、Txn、LeaseRevoke 和 Range，不需要 Go、Docker 或现有环境。应用可用所用语言的 etcd v3 客户端发等价调用。比仅用固定配置多了续约和异常处理；若只需核对持久配额、不需要在线发现，可继续用 [MySQL 固定版本](../../docs/scenarios/warehouse-quota-reload.md)，不用引入 etcd。

## 核对结果与限制

Debian 13.7 x86_64、CPython 3.12.16、etcd 3.6.8 单节点回环，两次复跑：

- 错误普通 PUT 后在线键的 lease 为 0；撤销 A 租约后仍读到它。
- 正确更新保留 A 的租约，换班后只读到 B；旧修订写／删失败。即使拿到 B 的新修订，A 持自己的租约仍不能写或删。撤销 A 或未当选 C 的租约都不影响 B。
- 撤销 B 或等待未续约的 D 实际到期后，在线键消失，配额仍是 12。测试等待服务端确认消失，不依赖恰好两秒。

只验证单节点、键级发现与换班，不证明缓存即时失效、多节点故障切换、续约线程、真实派单、已在途订单撤回或外部写入隔离。若旧进程还能写订单库，目标库须另外校验所有权或业务版本；不能拿服务发现当跨库锁。

参考：[etcd API 中的租约及条件事务](https://etcd.io/docs/v3.6/learning/api/) · [v3.6.8 RPC 定义](https://github.com/etcd-io/etcd/blob/v3.6.8/api/etcdserverpb/rpc.proto) · [官方 Go KV 示例](https://github.com/etcd-io/etcd/blob/v3.6.8/client/v3/example_kv_test.go)。

<a id="station-handover"></a>

## 晚班已上线，早班进程为什么还能登记新包裹？

**建议把换班的生效点放在包裹库。** 7 号台的早班 A 先查到自己在线，随后卡住。等晚班 B 已接班、A 的租约已撤销，A 才提交 P2。只有在线预查和包裹唯一键的对照表仍让 A 写入，因为 P2 从未登记过。

只管发现时用上面的租约方案。需要阻止在途旧写时，所有登记入口都要在同一业务库里核对派单身份。下例适合已有 etcd、单机共用 SQLite、允许短暂停单的打包台。若没有服务发现需求，直接在业务库交接更简单。不要让两台机器各用一份本地表。

### 在哪里接入

| 接入点 | 做法 | 失败后怎样处理 |
| --- | --- | --- |
| 换班控制端 | 读在线键并核对当前班次，记下键的修改修订与租约。为 B 申请独立租约。调用 [freeze](handover.py)，按原身份把 7 号台从 `ACTIVE` 改为 `PAUSED`，递增代次，持久化目标及原比较条件 | 旧写先占住写事务时可遇到 `SQLITE_BUSY`。先提交的包裹保留。退避后重试整笔，条件不符就查当前计划，不覆盖 |
| 在线注册与恢复 | 释放数据库写锁后调用 [resume](handover.py)。若未读到预期目标，按原修改修订与原租约发 [etcd 条件事务](verify_handover.py)，绑定新租约。线性一致读确认目标的代次、进程与租约，再按整份暂停计划有条件地启用 | 响应丢失就重开库读取原计划。目标已匹配就跳过发布。读不到键、同名异租约或旧修订失效且目标不符，保留暂停并核查。不要拿新修订替换旧条件。迟到的确认也不能启用下一份计划 |
| 打包登记入口 | [pack](handover.py) 用 `BEGIN IMMEDIATE` 取得写权限，在同一事务里核对活动身份、按包裹号查重并插入。包裹号和订单号须是非空字符串 | 暂停或旧身份返回 `FENCED`。当前班次重扫同包裹同订单返回 `REPLAY`，换订单返回 `CONFLICT`。提交前异常回滚，重试仍带原包裹号 |

使用专用连接，示例显式配置 `isolation_level=None` 和 `LEGACY_TRANSACTION_CONTROL`。这里每个包裹只关联一个订单。数字 42 写入 SQLite 严格模式的 TEXT 列仍可能变成字符串，按原数字比对会误报冲突，所以在入口校验类型。示例固定 7 号台，在线键的值是代次和进程名组成的 JSON 数组，租约来自键的元数据。与上节的演示字符串格式不同，两个用例各用新实例。

身份由可信控制端随任务发放。旧任务不能从注册表复制当前代次后自行重试。示例假定所有写入者遵守同一入口，不提供身份认证和绕过数据库直写的防护。生产还需核对新进程就绪并持续续租。

### 复现与核对

使用 Python 3.12 及以上标准库、SQLite 3.37 及以上和官方 etcd 3.6.8。macOS arm64 可从[官方发行包](https://github.com/etcd-io/etcd/releases/download/v3.6.8/etcd-v3.6.8-darwin-arm64.zip)取得可执行文件，对照[校验清单](https://github.com/etcd-io/etcd/releases/download/v3.6.8/SHA256SUMS)验证 ZIP。把 `ETCD_BIN` 设为解包后的 etcd 绝对路径，或保证该版本在 PATH 中。仓库根执行以下命令，保持 Python 断言开启。

```sh
python3 -B labs/etcd-packing-station-lease/verify.py --handover
python3 -B labs/etcd-packing-station-lease/verify.py
python3 -B labs/etcd-packing-route-mod-revision/verify.py
```

[启动脚本](verify.py)只在回环地址启动临时单节点。[第一条的断言](verify_handover.py)在冻结后重开 SQLite，向真实 etcd 发事务，成功后主动抛出超时模拟回复丢失。再重开时核对 B 的修改修订未变化。一个控制线程读到 B 后暂停，另一个连接完成 B 的交接并发起下一次换班，再放开旧线程。

```text
etcd Version: 3.6.8
P1 committed first; freeze got SQLITE_BUSY, retry paused both workers
lost reply recovered: unguarded P2=A; guarded A refused, P2=B once
late activation refused; assignments P1=A/1 P2=B/2 P3=A/3
changed revision, wrong lease, missing key: PAUSED; P4 absent
SQLite 3.50.4
```

**2026-12-20 实测**　macOS 26.5 arm64、CPython 3.13.7，以上联调独立运行三次。逐行核对 P1 至 P3 的订单、代次和进程，P2 插入失败后无残留，原号重试只保留一行。P3 单独改错代次、进程、租约均拒绝。另两条命令回归在线键到期、撤销和[路由删除重建](../etcd-packing-route-mod-revision/README.md)。

**边界**　只有业务库提交暂停后，旧写才被挡住。etcd 与 SQLite 分开提交，确认在线后租约仍可能消失，业务库不会随之自动暂停。若要求一失联就停止写入，不能仅靠这套计划交接。未测真实网络断连、多节点故障、数据库回档、跨机接管或下游实物操作去重。

[etcd 事务与租约](https://etcd.io/docs/v3.6/learning/api/) · [etcd 一致性保证](https://etcd.io/docs/v3.6/learning/api_guarantees/) · [SQLite 写事务与忙重试](https://www.sqlite.org/lang_transaction.html) · [返回仓区场景](../../docs/scenarios/warehouse-quota-reload.md#station-handover)
