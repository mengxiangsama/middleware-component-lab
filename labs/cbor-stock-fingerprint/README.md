# Go CBOR 为库存快照生成可复现的内容指纹

## 在项目中解决什么问题

仓库和对账服务用 CBOR 交换库存快照。两个发送方可能用不同的字段顺序编码同一份库存记录，直接计算原始报文的摘要会得到不同值。对账服务先按约定字段解码，再用确定性 CBOR 编码并计算 SHA-256，就可以用内容指纹核对同一个 SKU 和修订的重传内容。[RFC 8949 确定性编码](https://www.rfc-editor.org/rfc/rfc8949.html#section-4.2.1)

## 怎么接入

1. 引入 [fxamacker/cbor](go.mod)，定义快照字段 `sku`、`rev` 和 `units`。在创建解码模式时启用 `DupMapKeyEnforcedAPF` 和 `ExtraDecErrorUnknownField`，使重复键和未定义字段返回错误。业务层还要求有 SKU、正修订号和非负库存数。[Decoder 选项](https://pkg.go.dev/github.com/fxamacker/cbor/v2#DecOptions)
2. 解码成功后，用 `CoreDetEncOptions()` 创建的模式重新编码结构体。对账服务对重编码后的字节计算 SHA-256，并保存或比较指纹。库存数量或修订号属于参与编码的字段。[CoreDetEncOptions](https://pkg.go.dev/github.com/fxamacker/cbor/v2#CoreDetEncOptions) · [指纹代码](fingerprint.go)

## 怎么运行和验证

使用 Go 1.24，从仓库根目录运行。

```sh
cd labs/cbor-stock-fingerprint
go test -mod=readonly -count=1 -v ./...
```

[测试](fingerprint_test.go)直接输入两段字段顺序不同的 CBOR 字节，字段值均为 SKU `A`、修订 `7` 和库存 `3`。

| 输入 | 核对结果 |
| --- | --- |
| 同一快照，字段顺序不同 | 确定性编码均为 `a3637265760763736b75614165756e69747303` |
| 把库存从 3 改成 4，或把修订从 7 改成 8 | 每次都有新的 SHA-256 指纹 |
| 重复键、未知字段、缺库存字段或截断的 CBOR | 返回错误 |

上述同一份快照的 SHA-256 为 `42d9b19b9c2df81c05ab8f731b651254d7a22bc164f2d8ab656ff50c7afbef19`。在 Go 1.24.2 和 cbor v2.10.0 上实测通过。[cbor v2.10.0](https://github.com/fxamacker/cbor/releases/tag/v2.10.0)
