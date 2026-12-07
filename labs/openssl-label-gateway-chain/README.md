# OpenSSL：本地验证面单网关证书通过，为什么实际握手失败？

**解决什么问题？** 证书文件能离线验证，只证明检查时提供了构建信任链所需的文件。服务部署如果只发送叶子证书，客户端只信任根但拿不到中间证书，实际 TLS 连接仍会失败。

**怎么使用？** 服务端证书文件以叶子证书在前、所需中间证书在后，私钥单独配置。客户端保留其既有的可信根和主机名校验，不因为验证失败而关闭校验或把随连接提供的证书当成新信任根。用和生产同样的 SNI，但在已授权的测试环境独立核对“离线证书文件”与“部署连接”。

## 部署动作

1. 证书更新前，在测试环境用可信根和中间证书验证网关主机名：

   ```sh
   openssl verify -CAfile root.pem -untrusted intermediate.pem \
     -verify_hostname label-gateway.lab.invalid leaf.pem
   ```

2. 把叶子证书和中间证书按顺序拼成服务端证书包，配置网关使用它；用独立的私钥文件。不要把根私钥拷到网关；通常不需要把自签根放到服务器发送的证书包。先核对新配置再重新加载网关。
3. 用新客户端连接目标 TLS 地址，显式使用期望主机名，检查信任链、SNI 和主机名，不复用已有会话。可用 `openssl s_client -showcerts` 看服务端实际发送的证书，配合 `-verify_return_error`、`-verify_hostname` 和匹配的信任库判定。证书链通过后还要检查实际业务响应。

## 运行与验收

需要 Python 3 和 OpenSSL 3.5 命令行。实验生成专用、短期的测试根、中间和叶子证书（不使用真实域名或已有私钥），用 Python SSL/真实 TLS 握手连接回环服务。根信任库与每次连接隔离，脚本完成后清理整个专用临时目录。

```sh
python3 -B labs/openssl-label-gateway-chain/verify.py
```

| 对照 | 结果 |
| --- | --- |
| 离线提供根、叶子和中间证书 | `leaf.pem: OK` |
| TLS 服务只发送叶子；客户端只信任根 | OpenSSL 验证错误 20 |
| 同叶子，加上正确中间证书，主机名正确 | 握手成功，收到 `label:000031` |
| 完整链，但客户端请求错主机名 | 验证错误 62 |

实测基于本机 TLS 和临时证书。不测浏览器可能已有的中间证书缓存、生产信任库、跨签证书、真实网关证书部署或续期。

参见 [openssl verify](https://docs.openssl.org/3.5/man1/openssl-verify/) · [Python SSL 证书链](https://docs.python.org/3/library/ssl.html#ssl.SSLContext.load_cert_chain) · [TLS 1.3 证书报文](https://www.rfc-editor.org/rfc/rfc8446#section-4.4.2)。
