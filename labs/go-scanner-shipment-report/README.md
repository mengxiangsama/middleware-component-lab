# Go bufio.Scanner：发货报表不把读取失败当作结束

**解决什么问题？** 仓库的 NDJSON 导出一行一个运单。第二行的备注有 80 KiB，Go 默认 Scanner 在此停止。下游若只循环 `Scan()`、不查 `Err()`，会把第一条的 2 件当成整份报表总数。

**怎么用？** 在第一条之前调用 `Scanner.Buffer` 配置业务允许的每行缓冲上限。流结束时总是检查 `Err()`，解析、字段校验和整次读入全部通过才把结果交给发布器。读到一半发生错误时整份报告不发布，不扩大到无限缓冲。

## 最小接入

1. 用 `bufio.NewScanner(input)` 读取真正逐行的 NDJSON，并按供应商约定设置缓冲上限。实验用 128 KiB；Scanner 实际可容纳的最长正文还要考虑换行所需空间。CSV 引号内可以换行，不应套用这种切分方法。
2. 把 `scanner.Bytes()` 立即解析为业务记录，逐条验证。测试把运单号当字符串、件数当有界整数，不把 `000021` 变成数字。
3. 读取失败或坏行时返回行号和错误，不返回上一批累加后的中间值。若要边读边写文件，应先写独立临时输出，验证完全通过才交付；本例只在内存中暂存。

## 运行和核对

Go 1.21+，只依赖标准库。在仓库根目录运行：

```sh
(cd labs/go-scanner-shipment-report && GO111MODULE=off go test -count=1 -v)
```

| 读取方式 | 核对结果 |
| --- | --- |
| 使用默认缓冲，只看读取循环 | 只处理第一行，2 件；实际已有扫描错误 |
| 查 `Err()` 并设 64 KiB | 第二行报错，不返回部分结果 |
| 查 `Err()` 并按约定设 128 KiB | 3 个运单、14 件，保留前导零 |
| 超过 128 KiB、损坏 JSON 或件数为零 | 都拒绝整份报告，不回传先前 2 件 |

只验证本机独立文件、真实标准库和合成数据。没有测试大批量内存容量、流关闭后的重试、网络上传或生产接口。参考 [Scanner.Buffer](https://pkg.go.dev/bufio#Scanner.Buffer) · [Scanner.Err](https://pkg.go.dev/bufio#Scanner.Err) · [Go 1.26.2 源码](https://github.com/golang/go/blob/go1.26.2/src/bufio/scan.go)。
