# OpenSSL：叶子证书没到期，中间证书也可能让网关失效

**解决什么问题：** 发货入口的叶子证书还有十天，但是它的中间证书只剩一天。监控只检查叶子会显示正常；用当前客户端信任关系验证两天后的证书链，就会失败。

**怎么使用：** 以客户端已信任的根，加上网关应发送的中间证书，分别核对主机名、用途和链的有效窗口。单张证书的 `openssl x509 -checkend 172800` 适合报警，不代表整条链。离线用 `openssl verify -attime <未来的 Unix 秒>` 预演证书自身有效期，不动系统时间，也不关闭证书校验。

```sh
sh labs/openssl-intermediate-expiry-window/verify.sh
```

需要 OpenSSL CLI 和 Linux shell。OpenSSL 3.5.9 实测生成一次性根、中间与叶子：当前链通过，48 小时窗口叶子通过而中间报警；用相同根、主机名和验证用途在未来时点检查，OpenSSL 返回 depth 1 的证书过期错误。这里只验证专用合成链和时间窗口，不接任何真实 TLS 服务、域名或私钥，不预测替代签发链与真实客户端的信任库。部署后仍应向自己的入口做实际握手，核对正在提供的链。

[OpenSSL verify](https://docs.openssl.org/3.5/man1/openssl-verify/) · [验证选项与 attime](https://docs.openssl.org/3.5/man1/openssl-verification-options/) · [OpenSSL x509](https://docs.openssl.org/3.5/man1/openssl-x509/)
