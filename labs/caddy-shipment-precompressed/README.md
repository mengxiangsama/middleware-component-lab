# Caddy 预压缩文件：让发货报表的 gzip 和原文一致

**解决什么问题？** 仓库刷新同一路径的发货 CSV 后，浏览器和接口脚本可能都拿到 200，却对同一天算出不同件数。原因可以是 Caddy 直接交付旁边旧的 `shipment.csv.gz`，而未请求 gzip 的客户端读到了新原文。

**怎么用？** Caddy `file_server { precompressed gzip }` 会按客户端的 `Accept-Encoding` 选择已经存在的旁挂压缩文件。先把 CSV 和从这份原文生成的 gzip 放进同一个版本目录，校验解压内容与原文一致，验证通过后才把该版本链接交给客户端。如果没有构建新的 gzip，不要保留旧的旁挂文件。

## 最小接入

1. 准备 Caddy 及两个合成示例文件。构建 gzip 用 `gzip -n -c shipment.csv > shipment.csv.gz`，发布前可用 `gzip -dc shipment.csv.gz | cmp - shipment.csv` 核对。
2. 在 [Caddyfile](Caddyfile) 的 `root` 指向导出目录，启用 `file_server` 的 `precompressed gzip`。本实验直接连接环回 HTTP，不启动管理端口和自动 HTTPS。
3. 分别发带 `Accept-Encoding: identity` 和 `Accept-Encoding: gzip` 的 GET 请求，记录 `Vary`、`Content-Encoding`，比较解压后的行、运单号和总件数，不能只看状态码。

## 运行

依赖 Caddy 2.11.9、Python 3.9+；不需要额外 Python 依赖或容器。用绝对路径传入本机 Caddy：

```sh
python3 -B labs/caddy-shipment-precompressed/verify.py --caddy /absolute/path/to/caddy
```

| 阶段 | 请求 identity | 请求 gzip |
| --- | --- | --- |
| 初始原文和 gzip 一致 | 000021，2 件 | gzip，000021，2 件 |
| 只更新原文 | 000021 与 000038，7 件 | 旧 gzip，仍 2 件 |
| 移除旧旁挂文件 | 000021 与 000038，7 件 | 回退原文，7 件，无 gzip 编码 |
| 从新原文重新生成 gzip | 000021 与 000038，7 件 | 新 gzip，7 件，解压字节等于原文 |

所有阶段核对 200 和 `Vary: Accept-Encoding`。实测限定单节点本机 HTTP，不涉及多机同时发布、代理/CDN 缓存、动态压缩或生产报表。脚本结束只停止自己启动的 Caddy，并删除本轮文件。

参考 [Caddy file_server 官方参数](https://caddyserver.com/docs/caddyfile/directives/file_server) · [v2.11.9 文件服务源码](https://github.com/caddyserver/caddy/blob/v2.11.9/modules/caddyhttp/fileserver/staticfiles.go) · [官方发布](https://github.com/caddyserver/caddy/releases/tag/v2.11.9)。
