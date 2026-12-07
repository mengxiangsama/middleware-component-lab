# OpenSSL 和 mTLS：让退役扫码机的证书不再访问面单

**解决什么问题？** 退役扫码机的客户端证书仍在有效期内。网关若只校验证书签名与日期，不知道本机信任的 CA 已撤销该证书。

**怎么用？** 维护 CA 颁发记录，在撤销后签发适用的证书吊销列表（CRL）。在**校验客户端证书的一端**加载可信 CA 和新 CRL，同时启用叶子证书的撤销检查。用仍有效与已撤销的合成客户端各进行一次真实握手并看业务响应；不要仅看 CRL 文件是否存在。

## 最小接入

1. 在 CA 流程中撤销明确的证书序列号并生成新 CRL。在实验里由 `openssl ca -revoke` 和 `openssl ca -gencrl` 操作一次性 CA，配置见 [ca.cnf](ca.cnf)。真实环境用组织既有的签发与吊销流程，不复用实验 CA。
2. 网关设置 `CERT_REQUIRED`，载入含 CA 和 CRL 的信任文件，再启用客户端叶子的撤销检查。示例的 Python `ssl.SSLContext` 使用 `load_verify_locations` 与 `VERIFY_CRL_CHECK_LEAF`。如果网关使用其他运行时，应使用对应的参数，而不是照搬设置名。
3. 运维要监控 CRL 有效期和更新，部署前用两类证书及「列表未装载」的失败对照验收。证书校验之外仍要独立实施账户与服务权限控制。现存长连接或已恢复的会话，这个实验没有覆盖。

## 复现

依赖 OpenSSL 3.x 与带 `ssl` 的 Python 3.9+：

```sh
python3 -B labs/openssl-scanner-client-revocation/verify.py
```

| 环回 TLS 1.2 测试 | 服务器验证 | 面单服务响应 |
| --- | --- | --- |
| 列表已载入但未启用检查，使用已撤销实验凭据 | 0 | 有 |
| 已启用且列表齐全，有效客户端 | 0 | 有 |
| 已启用且列表齐全，退役客户端 | 23，已撤销 | 无 |
| 已启用但没载入列表，有效客户端 | 3，无法取得 CRL | 无 |

只在本机生成一次性证书、私钥与 CRL，对照真实握手和固定测试字节。不做外网接入、OCSP、自动刷新、证书会话恢复或跨证书链全量检查。测试结束删除全部密钥和临时文件。

参考 [openssl-ca](https://docs.openssl.org/3.5/man1/openssl-ca/) · [OpenSSL 校验选项](https://docs.openssl.org/3.5/man1/openssl-verification-options/) · [Python SSL verify_flags](https://docs.python.org/3.12/library/ssl.html#ssl.SSLContext.verify_flags)。
