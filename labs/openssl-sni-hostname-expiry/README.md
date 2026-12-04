# OpenSSL 检查发货入口实际选择的证书、域名和有效期

## 这个组件在项目中解决什么问题

仓库 API 通过 HTTPS 共用一个入口。证书文件可能还没过期，但客户端不发送正确的 SNI 时拿到的是默认证书，或客户端不信任签发证书。只读本地证书日期不能证明真正的 TLS 入口可用。

OpenSSL `s_client` 用于带 SNI 建立连接、核对主机名和信任；`x509 -checkend` 用于测一份已取得的证书是否会在预警窗口内过期。三项需独立判断。

## 怎么使用

1. 准备 OpenSSL 3.5 和 Python 3.9+。探测目标由自己控制；实验用保留的 `.test` 域名、一次性证书和本机回环，运行 [验证脚本](verify.py) 即可。Python 的 TLS 服务按 SNI 从两张证书中选择，OpenSSL CLI 作独立客户端。
2. 实际排查时按客户端期望设置 `-servername 目标域名`、`-verify_hostname 目标域名` 和 `-verify_return_error`。连接可指向经过授权的具体网关地址，使用对应信任库，不能为了让检查通过而跳过信任校验。
3. 在确认拿到的是目标虚拟主机实际使用的证书之后，再对其执行 `openssl x509 -in cert.pem -noout -checkend 86400` 等有效期预警。注意证书未过期不代表主机名、信任链或应用就绪。

```sh
python3 -B labs/openssl-sni-hostname-expiry/verify.py
```

## 怎么核对结果

Debian 13 x86_64 云电脑、Python 3.12.16、OpenSSL CLI 3.5.9。实际 TLS 握手，无外部 DNS 和生产流量。

| 检查 | 实测 |
| --- | --- |
| 发目标 SNI、核对目标域名、使用正确测试信任库 | 验证通过 |
| 不发送 SNI | 命中默认证书，核对目标域名失败；改为核对默认域名则通过 |
| 正确 SNI 和域名但错误的测试信任库 | 握手校验拒绝 |
| 两天有效的目标证书 | 1 天预警窗口通过，3 天窗口触发预警 |

一次性私钥和证书随临时目录清理。未测实际 ACK、Ingress、域名或证书续签；这是用于拆分问题的最小复现。

- [OpenSSL s_client](https://docs.openssl.org/3.5/man1/openssl-s_client/) · [OpenSSL x509](https://docs.openssl.org/3.5/man1/openssl-x509/) · [OpenSSL 官方 s_client 源码](https://github.com/openssl/openssl/blob/openssl-3.5.9/apps/s_client.c)
