# Cosign + SHA-256 签名发布清单

发货服务发布文件经过上传、下载或中转后，部署方需要确认文件和发布方交付的一致。发布方先生成 `SHA256SUMS`，再用 Cosign 私钥签名清单。部署方用可信公钥验证清单，再逐项检查下载文件的 SHA-256 摘要。这样即使下载文件和摘要清单一起被改动，原签名也无法验证通过。

## 怎样接入发布流程

1. 构建任务对最终交付文件计算 SHA-256，生成常见校验工具可读取的 `SHA256SUMS`。签名任务用 `cosign sign-blob` 签名清单，发布文件、清单和 `release.sigstore.json` 签名包。
2. 部署任务从独立可信渠道配置发布方公钥，用 `cosign verify-blob` 检查签名包和清单。验签通过后，再用 `sha256sum -c SHA256SUMS`（macOS 可用 `shasum -a 256 -c SHA256SUMS`）核对实际下载的文件。任一步失败时停止部署。
3. 私钥由发布方保管。签名覆盖清单的字节，文件摘要将制品与清单关联。漏洞检查需要另行扫描制品或 SBOM。

## 运行验证

下载并校验官方 Cosign 3.1.6，在仓库根目录用 Python 3 运行。可在命令末尾传入 Cosign 路径。

```bash
python3 labs/cosign-release-manifest/verify.py
```

[验证脚本](verify.py)只给合成文件的校验清单签名。脚本自动创建带随机口令的一次性密钥，签名后立刻删除私钥，运行结束清理测试文件。测试签名配置不包含外部服务，验签使用本地公钥及 `--insecure-ignore-tlog`，范围是独立公钥下的签名完整性，不验证公开透明日志或签名时间。本实验在禁止网络访问的进程中实测。

| 操作 | 实测结果 |
| --- | --- |
| 原始 `SHA256SUMS` 和原始发布文件 | Cosign 验签通过，文件 SHA-256 与清单一致 |
| 仅替换发布文件 | 文件 SHA-256 与已签名清单不一致 |
| 同时替换发布文件和清单中的摘要 | Cosign 返回退出码 1，并报告 `invalid signature` |

## 官方资料

- [Cosign 3.1.6 发行版](https://github.com/sigstore/cosign/releases/tag/v3.1.6) · [Cosign 下载及校验](https://docs.sigstore.dev/cosign/system_config/installation/)
- [自管签名密钥](https://docs.sigstore.dev/cosign/key_management/signing_with_self-managed_keys/) · [文件签名](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/) · [验签](https://docs.sigstore.dev/cosign/verifying/verify/)
