# Go CSV 续读：文件指针不等于已登记到哪一票

## 这个组件在项目中解决什么问题

发货 CSV 一票可有带引号的多行备注，货号要保留前导零。已经登记第一票后重开文件，若把底层 `file.Seek(0, io.SeekCurrent)` 当进度，CSV 读取器预读可能已将指针推到结尾，后两票就漏了。逐物理行数也会把一条多行记录拆开。

## 怎么使用

1. Go 1.21+，仅用标准库。导入适配层先保存不可变的完整文件，固定 CSV 模板（编码、字段数、表头、分隔符、引号）。进度键至少含供应商批次、文件版本、模板版本和最后已确认的字节位置。本例读取整份文件摘要绑定版本，适合小文件；对象存储可使用经过核对的不可变版本。
2. 只在 `csv.Reader.Read()` 和业务字段均成功后读取 `InputOffset()`。设新 parser 从绝对偏移 `base` 创建，则候选位置是 `base + r.InputOffset()`。进度只在业务写入成功后保存；MySQL 实际接入应把该票写入和确认位置放在同一事务，或用既有业务键重放来覆盖提交与进度更新间的空窗。不要把客户端传来的偏移当已确认状态。
3. 重开时验证还是同一密封文件，再用已确认绝对位置 `Seek`，恢复相同的字段规则；只在首次读取表头。畸形行给出异常，不推进这一票位置。数据修正后走新的批次/审核流程，不在旧文件上原地替换并续旧游标。

核心代码见 [checkpoint.go](checkpoint.go)。返回的是候选进度，不会替调用方提交。

```go
row, next, err := reader.Next()
if err != nil {
    // EOF 正常结束；其他错误保留旧位置并记录。
    return err
}
return writeShipmentAndCheckpointInOneTransaction(row, next) // 项目实现
```

## 怎么核对结果

```sh
GO111MODULE=off go test -count=2 -v ./labs/go-csv-shipment-offset
```

托管 Debian 13 x86_64、Go 1.27.5。实际创建原始 CRLF CSV，首票有中文、引号和内嵌换行。文件指针预读到尾；按 `InputOffset()` 关闭重开逐票续读，仍得到 `000042/000043/000044` 共 7 件。相同长度但内容不同的文件拒绝旧进度；坏件数和坏引号均不得产生新进度。

验证本地文件读写、重开和业务记录序列，进度及登记模拟保存在内存。没有 MySQL 事务联调、断电、远端 Range、生产承运商或超大文件性能证明。

[Go encoding/csv InputOffset](https://pkg.go.dev/encoding/csv#Reader.InputOffset) · [Go 官方 CSV 测试](https://github.com/golang/go/blob/go1.27.5/src/encoding/csv/reader_test.go)
