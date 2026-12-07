# HTTPX 发货下载：压缩包长度不是导入后的长度

**解决什么问题？** 仓库下载发货报表，服务返回 gzip。HTTP 的 Content-Length 是传输中的压缩长度，可能比交给 CSV 解析器的内容小很多。只检查这个响应头，不能执行导入层约定的实际字节上限。

**怎么用？** 先检查 HTTP 状态，再通过 HTTPX 的 `iter_bytes()` 逐块读解码内容，按解码后的字节累计。当加入下一块会超预算时立即退出，不把部分内容返回或用于替换旧报表。用 `iter_raw()` 做线上的压缩字节对照，不要把两种单位混用。

## 最小接入

1. 在导入契约明确预算是传输体、解码体、单行大小还是业务记录数。本例只限制返回给导入层的累计解码体大小。
2. 使用 `client.stream(...)` 并调用 `raise_for_status()`。解码块变长或预算不足会拒绝整份，出错后保留上次已成功结果。要限制耗时另设读超时与总预算。
3. HTTPX 解码器可先展开一段再交给 `iter_bytes()`。这里的 128 字节是应用获得的块大小，**不等于**解码器瞬时内存上限。处理不可信大响应还需要独立的资源与解码约束。

## 运行验证

需要 Python 3.9+、HTTPX 0.28.1（若未安装，可在隔离环境运行 `python3 -m pip install httpx==0.28.1`）：

```sh
python3 -B labs/httpx-shipment-decoded-budget/verify.py
```

本机 HTTP 返回同一个 80 行、240 件的合成报表：gzip 传输 246 字节，解码为 1,945 字节。限制 1,944 字节时，gzip 和 identity 都拒绝且不替换旧值；限制 1,945 时，两者都得到相同正文和运单号 `000021`。另确认 503 不进入导入。未验证生产下载、网络吞吐、CDN 或解码器资源上限。

参考 [HTTPX 流式响应](https://www.python-httpx.org/quickstart/#streaming-responses) · [HTTPX 0.28.1 解码器](https://github.com/encode/httpx/blob/0.28.1/httpx/_decoders.py) · [HTTP Content-Length](https://www.rfc-editor.org/rfc/rfc9110.html#name-content-length)。
