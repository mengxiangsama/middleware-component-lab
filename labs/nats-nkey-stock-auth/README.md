# NATS NKeys + Go：验证库存 Worker 身份

仓库 Worker 发布库存变化前，NATS 需要先确认连接方的身份。NATS 服务端保存该 Worker 的用户公钥，Go 客户端用对应的私钥签署服务端发出的随机质询。服务端验签通过后，客户端才能使用连接收发库存事件。

## 接入项目

1. 为每个需要接入的 Worker 生成一个用户 NKey，将公钥配置在 NATS 的 `authorization.users[].nkey`。使用嵌入式 NATS 时，可像 [测试](authentication_test.go) 一样配置 `server.Options.Nkeys`。
2. Worker 从自己的凭据来源加载密钥对，再用 `nats.Connect(url, nats.Nkey(publicKey, keyPair.Sign))` 连接。Go SDK 收到质询后调用签名函数，通过握手交给服务端的是公钥和签名。
3. 连接成功后，再发布 `warehouse.stock.updated`。NATS 签名验证发生在连接阶段，订阅方仍读取通常的库存事件正文。

## 本地验证

实测使用 Go 1.26.11、NATS Server 2.15.3、Go 客户端 1.56.0、NKeys 0.4.17。测试启动监听回环随机端口的嵌入式 NATS，临时密钥对保存在内存，测试结束时关闭 Broker。

```bash
go -C labs/nats-nkey-stock-auth test -count=1 -v
```

| 连接条件 | 实测结果 |
| --- | --- |
| 已登记的公钥与对应签名 | 客户端签署一次质询后连通，发布并收回 `warehouse-sku-101` 可用量 17 的事件 |
| 连接未提供 NKey 凭据 | 返回 `nats.ErrAuthorization` |
| 提供已登记的公钥、由另一把用户密钥生成签名 | 返回 `nats.ErrAuthorization` |

## 官方参考

- [NATS 连接认证与 NKey 用户](https://docs.nats.io/learn/security/authentication-basics#other-ways-a-user-entry-can-authenticate)
- [NATS Go SDK Nkey 选项](https://pkg.go.dev/github.com/nats-io/nats.go#Nkey)
- [NATS Server 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)
