# curl：下载失败不覆盖上一份发货对账表

## 这个组件在项目中解决什么问题

定时任务每天抓取发货对账 CSV。若直接写 `current.csv`，对方故障时可能把上一份可用报表覆盖成错误 JSON，或得到截断的文件。期望是四种失败都保留上一份，只有完整、格式正确的新报表才替换。

## 怎么使用

1. 在与目标文件同一个目录创建私有临时文件。用 curl 的 `--fail-with-body` 将 HTTP 4xx/5xx 变为失败退出，同时把响应隔离在临时文件；用 `--write-out '%{http_code}'` 读状态码。curl 退出 0 也不代表 HTTP 200，例如本例的 302，需要明确判定。
2. 为连接和整个传输设置超时。不跟跳转；练习用 `--disable` 避免加载本机 curlrc、用 `--noproxy '*'` 保证回环不走代理。生产接入应按内网和代理策略调整，只从已配置的可信报表地址下载。
3. Python 验证表头、列数和整数分，确认至少有一条记录，再用同目录 `os.replace` 替换旧报表。任一环节失败时删除临时文件、保留旧数据，并在看板标记报表更新时间。

从仓库根目录执行，需要 Python 3 和 curl 7.76.0+：

```sh
python3 -B labs/curl-shipment-report-safe-refresh/verify.py
```

| 回环服务响应 | 实测 | 本地文件 |
| --- | --- | --- |
| 503，错误 JSON | curl 退出 22 | 留存上一份 |
| 200，实际字节短于声明长度，已下载部分本身是合法 CSV | curl 退出 18 | 留存上一份 |
| 200，正文是错误 JSON | 表头不匹配 | 留存上一份 |
| 302，无正文 | curl 退出 0，但非 200 | 留存上一份 |
| 完整 200，合法 CSV | 校验通过 | 替换成新版本 |

Debian 13 x86_64、CPython 3.12.16、curl 8.14.1，真实回环 HTTP 与本地文件实测。没有连接生产服务、验证断电刷盘或并发发布。源站正常结束传输却给了“合法但缺行”的文件时，需单独核对报表日期、行数或摘要，下载成功并不保证业务完整。若多个任务可能同时发布，单独做版本判定或加锁。

参考：[curl 参数文档](https://curl.se/docs/manpage.html#--fail-with-body) · [curl 8.14.1 官方参数示例](https://github.com/curl/curl/blob/curl-8_14_1/docs/cmdline-opts/fail-with-body.md) · [curl 退出码](https://everything.curl.dev/cmdline/exitcode.html)
