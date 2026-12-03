# Go fsnotify 原子替换配置后的热加载

仓库发货 Worker 在运行中可能需要调整每批处理条数。配置发布程序可以先把新 JSON 写到临时文件，关闭文件后用同目录的 `rename` 替换 `worker.json`。Worker 监听配置所在的目录，重新读取替换后的文件，只启用通过校验的配置。

| 组件 | 在项目里的用法 |
| --- | --- |
| 配置发布程序 | 把完整内容写入同目录临时文件，关闭后发布到固定配置路径。 |
| Go `fsnotify` | 监听父目录，用事件路径识别配置文件的创建、写入、重命名和移除事件。 |
| 发货 Worker | 解析并检查 `batch_size`，有效时更新当前设置，读取或校验失败时沿用前一次有效设置。 |

## 接入步骤

1. 启动时调用 [WatchConfig](reload.go)。它先用 `watcher.Add` 订阅父目录，再读取初始配置并通过更新通道告知 Worker。文件被替换后，父目录的订阅仍能观察目标路径。
2. 发布端用同目录临时文件完成写入，再调用 `os.Rename` 发布。接收端按 `Event.Name` 判断是否为目标文件。一次替换可能产生多个事件，收到事件后读取目标路径当前的完整快照。
3. 先将 JSON 解码到新的 `Settings`，并校验批量大小是正数，再启用新的设置。更新结果携带当前设置和本次错误，方便继续使用有效设置并记录原因。
4. Worker 停止时，取消传给 `WatchConfig` 的上下文。监听循环退出后关闭文件系统监听器。

## 运行与验证

需要 Go 1.24 或更高版本，示例固定使用 fsnotify v1.10.1。从仓库根目录运行测试，配置文件和发布临时文件都在测试专用临时目录中。

```sh
go -C labs/fsnotify-worker-config-reload test -count=1 -v -timeout=25s
```

在 macOS ARM64、Go 1.24.2 上实测，测试先等待初始设置，再逐次通过同目录原子替换发布三个版本。每次发布都等待相应的文件系统事件及处理结果。这组测试的目标路径事件为 `REMOVE`，收到事件后按原路径重读可以取得已替换的新文件。

| 发布内容 | Worker 当前批量大小 |
| --- | ---: |
| 初始有效配置 | 16 |
| 有效配置 `{"batch_size":32}` | 32 |
| 截断 JSON `{"batch_size":` | 32，返回 JSON 语法错误 |
| 有效配置 `{"batch_size":64}` | 64 |

## 官方资料

- [fsnotify v1.10.1 发行说明](https://github.com/fsnotify/fsnotify/releases/tag/v1.10.1)
- [fsnotify 父目录监听说明](https://pkg.go.dev/github.com/fsnotify/fsnotify#hdr-Watching_a_file_doesn_t_work_well)
- [fsnotify Watcher 和事件 API](https://pkg.go.dev/github.com/fsnotify/fsnotify)
