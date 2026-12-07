# Go CSV：延后写库时怎样保住每条发货记录？

**解决什么问题？** 发货 CSV 想先装满一批，再提交给批量写入或工作队列。若开启 Go `encoding/csv.Reader.ReuseRecord`，直接把每次 `Read()` 得到的切片放入批次，后续读取可能改写同一个底层数组，最终批次里留下三条相同运单。

**怎么使用？** 最简单是不启用 `ReuseRecord`。若在已验证的优化路径使用它，要在下一次 `Read` 前 `slices.Clone(row)` 或映射为自己的值类型，再跨批次、协程或写入队列传递。只关闭协程并发不能解决复用：本例是单线程也会串行改写。

## 业务场景与依赖

标准库 `encoding/csv` 负责解析字段，应用负责保留每行快照、校验件数和安排批量写入。示例使用无表头的三个字段：运单号、SKU、件数。保留 `000015` 和 `000042` 的前导零，不把 ID 当数字。生产接入还需单独校验表头、字段类型、件数及业务唯一键。

```go
r := csv.NewReader(src)
r.FieldsPerRecord = 3
r.ReuseRecord = true
for {
    row, err := r.Read()
    if errors.Is(err, io.EOF) {
        break
    }
    if err != nil {
        return nil, err // 退回当前批次，不提交部分解析结果
    }
    batch = append(batch, slices.Clone(row))
}
```

若上线改造需要节省分配，先区分“读完立即使用和丢弃”与“留给后续用”。[Zstandard CSV 实验](../zstd-warehouse-csv-export/README.md)的计数器不保留数据行，本例的待写批次会保留。对 Go 字符串切片，复制切片元素已经足够；如果改为持有其他可变对象，仍须确认其所有权。

## 运行与核对

使用 Go 1.21 或更新版本（`slices`），无需外部模块。测试在三个同字段数的发货记录全读完后，以真实 CSV 解析结果检查 ID、SKU 和件数。

```sh
go test -count=3 -v ./labs/go-csv-shipment-row-reuse/verify_test.go
```

| 模式 | 最终批次 |
| --- | --- |
| 开启复用、直接追加 | 这三条实际全部变成 `000017,000044,1` |
| 关闭复用 | 依次保留 `000015/2`、`000016/5`、`000017/1` |
| 开启复用、先复制 | 同样保留每行，修改其中一行不会串改下一行 |
| 固定三列，后面一行缺列 | 返回 `ErrFieldCount`，没有交给调用方半批数据 |

实测不包含真实入库、重试、并发性能、分配率或大文件内存比较。参见 [Go CSV Reader 官方文档](https://pkg.go.dev/encoding/csv#Reader) 和 [Go 1.26.2 Reader 实现](https://go.googlesource.com/go/+/refs/tags/go1.26.2/src/encoding/csv/reader.go)。
