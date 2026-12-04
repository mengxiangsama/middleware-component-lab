# Node.js Streams：文件写慢时让发货导出主动暂停

## 这个组件在项目中解决什么问题

仓库导出大量对账记录，但文件、上传端或客户端下载速度可能变慢。如果导出程序循环调用 `write()`，不管返回值就继续，Node.js 仍会把尚未写完的数据排到内存。需要让读取进度跟随写入能力，同时不丢行、保持原顺序。

## 怎么使用

1. 源端实现 `Readable` 或使用已有流接口。`push()` 返回 false 时停下，等下次 `_read()` 再取数据。数据库分页或游标应按真实需求拉取，不能先把全表放进数组再包一层流。
2. 用 `node:stream/promises` 的 `pipeline(source, destination)` 接好流并等待 Promise。若手写，`write()` 返回 false 后要等 `drain`，同时处理错误和取消；false 是减速信号，不是写失败。
3. 关注 `writableLength` 和导出耗时。`highWaterMark` 是触发背压的阈值，不是进程内存的硬上限；读侧也有自己的缓冲。报表只有在流成功结束后才可进入发布流程；如果需覆盖旧文件，先写临时文件并核对，再替换，不能把 pipeline 结束当作磁盘持久性证明。

仓库根目录执行，不安装第三方依赖：

```sh
node --test labs/node-stream-export-backpressure/verify.mjs
```

| 256 段 × 64 字节，首段暂不确认写完 | 实测 |
| --- | --- |
| 直接连续 `write` 且忽略返回值 | 写侧排队 16,384 字节 |
| `pipeline`，两侧水位设置为 256 字节 | 写侧排队 256 字节，源只产出 8/256 段 |
| 放行写入 | 两种最终摘要一致，验证顺序和内容没变 |
| 写入端报错 | pipeline 拒绝，读取端被销毁 |

Debian 13 x86_64、Node.js 24.22.3；指标是 Node Writable 内部字节数，不是进程 RSS。真实流 API 配可控的内存写入端，未测生产数据库、网络或磁盘速度。

参考：[Node.js 官方流背压指南](https://nodejs.org/en/learn/modules/backpressuring-in-streams) · [Node.js Stream API](https://nodejs.org/docs/latest-v24.x/api/stream.html) · [上游 pipeline 测试](https://github.com/nodejs/node/blob/v24.x/test/parallel/test-stream-pipeline.js)
