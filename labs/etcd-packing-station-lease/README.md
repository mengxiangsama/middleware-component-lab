# etcd：打包台换班后只向当前进程派新单

## 这个组件在项目中解决什么问题

7 号台的配额是每批 12 件，早班进程 A 在线时会登记接单地址。刷新地址或状态时若用不带租约的普通 PUT，会把在线键变成永久键；A 下线后，调度器还能查到它。换班时，迟到的 A 也不能把接班的 B 删掉。目标是在线注册跟随进程退出，配额继续保留。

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
