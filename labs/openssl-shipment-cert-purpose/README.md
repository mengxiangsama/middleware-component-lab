# OpenSSL：证书能链到 CA，不代表网关和扫码枪的证书可以对调

**解决什么问题？** 内部发货网关启用双向 TLS。网关和扫码枪证书由同一 CA 签发，新证书仅做普通链验证都通过。但签发用途不同，把服务端证书放到客户端会让部署失败。

**怎么使用？** 在配置证书前分别检查服务端和客户端的预期用途。服务端还要用连接的域名核对主机名。单看签发链通过不够；不要为了通过校验跳过证书用途或放宽协议配置。

```sh
openssl verify -CAfile ca.pem -purpose sslserver -verify_hostname gateway.invalid gateway.pem
openssl verify -CAfile ca.pem -purpose sslclient scanner.pem
```

真实用法中，链上有中间证书要正确提供中间链；受信根以真实信任策略为准，不从任意对端输入提取后信任。离线检查通过只说明所核对的证书和参数满足验证；还需要在测试环境核对真实双向握手、端点部署和账号/设备授权规则。

## 最小实测

OpenSSL 3.5。命令创建临时 CA、两个用不同 EKU 签发的合成证书，结束即删；证书和私钥不发到外部。

```sh
sh labs/openssl-shipment-cert-purpose/verify.sh
```

两个证书都通过普通链验证；gateway 的 `sslserver` + 主机名、scanner 的 `sslclient` 均通过，交换用途的两次均因用途不符而拒绝。只验临时合成链和用途，不访问真实域名、TLS 服务、系统证书库或线上钥匙。

[openssl verify](https://docs.openssl.org/3.5/man1/openssl-verify/) · [OpenSSL 验证选项与用途](https://docs.openssl.org/3.5/man1/openssl-verification-options/) · [OpenSSL 验证测试](https://github.com/openssl/openssl/blob/openssl-3.5/test/recipes/25-test_verify.t)
