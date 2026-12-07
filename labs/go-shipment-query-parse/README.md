# Go net/url：区分未提供、无效和重复的发货筛选

## 这个组件在项目中解决什么问题

仓库对账接口允许不指定仓库来查合计；但仓库筛选不是空，而是被错误地 URL 编码时，接口不应误给总数。运单 `LAB+000021` 中的加号也必须按原样传递，不可当作空格或数字处理。目标是正确筛出 3 件、明确不筛选时合计 10 件、输入不合约时返回 400。

## 怎么使用

1. 客户端把原始业务值交给 `url.Values.Encode()`，不自己拼接转义：`url.Values{"ref": {"LAB+000021"}}.Encode()` 得到 `ref=LAB%2B000021`。
2. 服务端用 `url.ParseQuery(r.URL.RawQuery)`，一旦非 nil 错误就拒绝**整个查询**；不要继续使用可能已返回的部分参数。`r.URL.Query()` 会忽略解析错误，不适合做这条规则。
3. 对约定只能出现一次的字段，用切片区分缺失、空值与重复；然后再校验业务允许值和调用报表查询。无筛选与收到坏筛选不是同一种请求。

```go
values, err := url.ParseQuery(r.URL.RawQuery)
if err != nil {
    http.Error(w, "invalid query", http.StatusBadRequest)
    return
}
if warehouse, provided := values["warehouse"]; provided &&
    (len(warehouse) != 1 || warehouse[0] == "") {
    http.Error(w, "invalid filter", http.StatusBadRequest)
    return
}
```

仓库根目录运行，需 Go 1.22 或更新版本，只有标准库：

```sh
go -C labs/go-shipment-query-parse test -count=1 -v ./...
```

实际用 Go 1.26.2 在 Debian 13 x86_64 启动两个隔离 HTTP 服务：旧读取返回 200 和 10 件，新读取对错误转义（包括一项有效、另一项错误）、空值和重复返回 400；不带筛选仍是 10 件，北仓或正确编码运单返回 3 件，裸加号被拒绝。仅验证回环 HTTP、合成两条明细和已声明字段，不涵盖代理重复解码、实际库或权限。

参考：[Go net/url 官方 API](https://pkg.go.dev/net/url#ParseQuery) · [Go 1.26.2 实现](https://github.com/golang/go/blob/go1.26.2/src/net/url/url.go) · [Go httptest](https://pkg.go.dev/net/http/httptest)
