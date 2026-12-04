# OpenSSL Ed25519：先验签再导入供应商 CSV

## 解决什么问题，怎么使用

供应商上报两条发货明细共 7 件。文件与独立签名一起到达时，接收方希望证明收到的原始字节与签署时一致，再把明细交给入库处理。文件被手动改件数、换行被修改或拿错了供应商公钥，都不应写入。

需要 OpenSSL 3.5 和 Python 3.11+，无需联网或私有凭据。脚本只生成临时测试密钥：

```sh
python3 -B labs/openssl-ed25519-shipment-csv/verify.py
```

## 接入步骤

1. 在可信配置里按供应商绑定所接受的公钥。供应商用对应私钥签署原始 CSV 字节并同时发送 `.sig`。不要用上传者随文件附带的公钥代替配置里的公钥。
2. 接收方抽取一份不可变的文件内容，运行 `openssl pkeyutl -verify -rawin -pubin -inkey supplier-public.pem -in delivery.csv -sigfile delivery.sig`。只有退出码为 0 才读取同一份内容，别在验签之前重新编码或更改换行，也别验完后重新打开可被替换的上传路径。
3. 再检查 CSV 字段、唯一业务批号、金额/数量等规则。签名不加密、不证明业务内容真实，也不阻止一份有效文件被重放。轮换时管理新旧公钥的生效窗口和撤销策略，不把私钥写进代码或日志。
4. 本演示仅收小文件并在内存复制，实际入口应在读取前限制上传大小，针对实际规模选可控的隔离暂存和签名流程。

## 如何核对

真实 OpenSSL 对原始 CSV 验签成功，入库夹具读取 2 条合计 7 件。改件数、改变 CRLF 换行、用另一把公钥、截断签名全部被拒。本轮不接真实供应商或入库系统，不覆盖密钥分发、吊销或防重放。

[OpenSSL pkeyutl 官方文档](https://docs.openssl.org/3.5/man1/openssl-pkeyutl/#ed25519-and-ed448-algorithms) · [OpenSSL 官方源码](https://github.com/openssl/openssl/tree/openssl-3.5.9)
