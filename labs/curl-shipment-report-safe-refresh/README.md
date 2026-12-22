# curl：下载失败不覆盖上一份发货对账表

## 这个组件在项目中解决什么问题

定时任务每天抓取发货对账 CSV。若直接写 `current.csv`，对方故障时可能把上一份可用报表覆盖成错误 JSON，或得到截断的文件。基础入口仅检查传输与格式，以下四种失败会保留旧文件。源站少发一票却正常结束时仍会替换。已有封账明细或存在并发重算，请用[按仓库、业务日和修订号验收](#daily-statement)。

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

2026-12-04，Debian 13 x86_64、CPython 3.12.16、curl 8.14.1，真实回环 HTTP 与本地文件实测。没有连接生产服务、验证断电刷盘或并发发布。源站正常结束传输却给了“合法但缺行”的文件时，需单独核对报表日期、行数或摘要，下载成功并不保证业务完整。若多个任务可能同时发布，单独做版本判定或加锁。

参考：[curl 参数文档](https://curl.se/docs/manpage.html#--fail-with-body) · [curl 8.14.1 官方参数示例](https://github.com/curl/curl/blob/curl-8_14_1/docs/cmdline-opts/fail-with-body.md) · [curl 退出码](https://everything.curl.dev/cmdline/exitcode.html)

<a id="daily-statement"></a>

## 收到完整的 200，怎样发现少票、串票和旧日账迟到？

**解决什么业务问题？** 北仓重算后，S-10 应付 150 分，S-11 应付 60 分。供应端也可能正常返回 200，只发一票，或把两票运费互换。后一种仍是两票、合计 210 分。另一个风险是第 2 版下载得慢，等它返回时第 10 版已生效。

**建议怎么使用？** 单机收取小型日账、已有独立封账明细时，把仓库、业务日和修订号一起核对，再逐票验收。按修订号保留只读成品，发布前复查已安装的最高版。只查网络错误可用上面的基础入口。若要原样交付指定导出任务的文件，改看[Go 断点续传与整份核对](../go-http-range-report-download/README.md#pinned-download)。本例允许行顺序变化，不能证明字节完全一致。见[场景选型](../../docs/scenarios/shipment-export-filter.md#daily-statement)。

### 接到下载任务和读取端

1. 从可信结账记录取得 `Approval`，不要从下载结果反推清单。仓库代码用大写字母开头，业务日用 `YYYY-MM-DD`，同仓同日修订号为单调递增的正整数，最多 12 位。允许跳版。封账表必须明确给出每票整数分，无票用空元组 `()`。缺报、查询失败和未封账必须在调用前拦下。
2. 上游返回一次 HTTP 200，且只有一条 `X-Report-Scope` 响应头，例如 `NORTH/2026-12-21/2`。正文是 UTF-8 CSV，表头为 `shipment_id,freight_cents`。单号区分大小写，首字符限英文字母或数字，后续允许下划线和短横线，总长不超过 64。金额用非负十进制整数分，最多 12 位，除 0 外不带前导零。
3. [下载逻辑](refresh.py)用 curl 的 `%{header_json}` 获取同一次传输的响应头数组。[日账逻辑](daily.py)拒收缺失、重复或不匹配的批次，在同一目录暂存，限 1 MiB，严格解析并拒绝重复编号。只允许全部单号与各自运费匹配。实际地址由可信配置提供，示例仅用回环 HTTP，未实现生产认证和授权。
4. 用专用本地目录，写者调用 `receive`，读者带着当前核准版本调用 `current`。两者返回确定的版本文件。以下为接入片段，`root` 是调用方的私有目录 Path，`url` 是已配置的下载地址。完整可运行入口见下文。

```python
from daily import Approval, current, receive

approved = Approval("NORTH", "2026-12-21", 2, (("S-10", 150), ("S-11", 60)))
receive(root, approved, url)
with current(root, approved).open("rb") as report:
    data = report.read()
```

### 迟到、冲突和恢复

- 目录按仓库和业务日隔离。下载前、发布前都在同一个持久锁文件上取非阻塞独占锁，网络传输期间不持锁。按 12 位补零文件名比较版本。已有更高版就拒绝，当前同版则重读成品，逐票一致才复用。发布后不再修改文件。读者拿到的是核对时的版本，后续发布不会改写这个路径。
- 新版用 `os.link` 一次创建如 `NORTH/2026-12-21/r000000000002.csv` 的正式目录项。临时名不参与选版。进程若在建链接前退出，重试整份下载。链接已建但回复丢失，重查成品即可。残留临时文件必须确认归属且写者已退出才能移除。硬链接本身无法禁止原地修改。所有参与者都要遵守此协议，不能删除锁文件或改写已发布文件。
- 锁忙时读写端都会收到 `BlockingIOError`，调用方可限次退避后重试。传输超时先重查，源数据错误需核对上游并重新交付。同版异账或磁盘内容异常要暂停交付，核实后按更高修订纠正。新版本未就绪时保留旧文件，不能拿旧账冒充新账。
- 每次扫描该仓当天的版本文件，核对明细要占内存。适合少量修订的小报表。未测试断电刷盘、跨主机或共享文件系统、历史回收和真实结账源。若上游同时错报审批和文件，或本机整体回档，本例无法独立发现。

### 复现和实测

Python 3.11+ 标准库、curl 8.4.0+、支持 `flock` 和硬链接的本地文件系统。仓库根运行，保留 Python 断言。测试使用动态回环端口和临时目录。

```sh
python3 -B labs/curl-shipment-report-safe-refresh/verify_daily.py
python3 -B labs/curl-shipment-report-safe-refresh/verify.py
```

2026-12-22，macOS 26.5 arm64、APFS、CPython 3.13.7、系统 curl 8.7.1。[日账验证](verify_daily.py)两次独立运行均通过。省略动态端口和子进程编号，关键输出如下。

```text
control: HTTP 200 accepted one missing shipment and two swapped charges
rejected 8 CSV errors, 5 scope errors and 2 oversized bodies; still revision 1
approved zero shipments on next day; prior day 150+60; replay and conflict without HTTP
cross-process: delayed 2 loses to 10; identical replay accepted; conflict rejected; busy recovered
exit before/after link: current=1/2; retry GETs=1/0; both recovered to 2
```

`verify_delivery` 核对每份文件与请求次数，已知长度和未声明长度的超限响应均退出 63。北仓次日与南仓同日均可按批准接收空表。第 10 版的一票零运费仍有明细。`contention` 让一个进程停在 HTTP 响应前，另一进程先发布，再核对两边结果。`recovery` 在建链接前或链接成功、清理临时名之前让子进程直接退出。[原回归](verify.py)仍只接受合法非空 CSV 的成功响应。

[curl 8.7.1 响应头和输出示例](https://raw.githubusercontent.com/curl/curl/curl-8_7_1/docs/cmdline-opts/write-out.md) · [下载大小限制](https://raw.githubusercontent.com/curl/curl/curl-8_7_1/docs/cmdline-opts/max-filesize.md) · [CSV 解析](https://docs.python.org/3.13/library/csv.html) · [进程锁](https://docs.python.org/3.13/library/fcntl.html) · [硬链接](https://docs.python.org/3.13/library/os.html#os.link)
