# etcd：用 ModRevision 拦住迟到的打包路由更新

## 这个组件在项目中解决什么问题

调度员读到打包台由东仓处理。后来路由被删除并重建为西仓；旧调度员再保存时，两次生命的键都可能显示 `Version=1`。只对比局部版本会把西仓覆盖回东仓。目标是同一集群中只修改仍与读到时一致的路由。

## 怎么使用

1. 对路由键做默认线性一致读；有且只有一个确切键后，保存该键的 `ModRevision` 和业务字段。不要拿查询响应头的全局 revision 代替这个键的修改号。
2. 在同一个 etcd Txn 中比较 `ModRevision` 并写入。响应非成功就重读，重新进行业务判断，不盲目自动覆盖。只比较 `CreateRevision` 可以区分这次创建，但同一轮创建中的其它编辑也需要拒绝。
3. 检查实际路由与容量，不只看 HTTP 状态。下游系统或其它存储内的写入不受这个事务保护。

Go 客户端的接入形式（etcd client/v3 3.6.x）：

```go
reply, err := cli.Txn(ctx).
    If(clientv3.Compare(clientv3.ModRevision(key), "=", observed.ModRevision)).
    Then(clientv3.OpPut(key, candidate)).
    Commit()
// err == nil 且 reply.Succeeded 才表示比较并写入实际生效。
```

从仓库根目录运行。需 Python 3 与官方 [etcd 3.6.8](https://github.com/etcd-io/etcd/releases/tag/v3.6.8) 二进制；测试用官方 JSON 网关发送等价事务，不需要 Go、Docker 或真实集群：

```sh
ETCD_BIN=/path/to/etcd python3 -B labs/etcd-packing-route-mod-revision/verify.py
```

在 Debian 13 x86_64、CPython 3.12.16 和 etcd 3.6.8 上实际核对：初始东仓 4、重建西仓 7，两个键生命阶段的 Version 都为 1。错误比较实际把西仓覆写成东仓 2；旧 ModRevision 拒绝并保留西仓 7，读新修订后成功更新西仓 9。另一个迟到写在同一 CreateRevision 内被拒绝。单节点回环试验，不涉及多节点、灾备还原、鉴权或跨库事务。

参考：[etcd MVCC 与 Txn API](https://etcd.io/docs/v3.6/learning/api/) · [etcd 3.6.8 RPC 定义](https://github.com/etcd-io/etcd/blob/v3.6.8/api/etcdserverpb/rpc.proto)
