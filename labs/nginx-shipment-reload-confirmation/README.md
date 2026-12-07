# NGINX：确认发货入口的新配置真正生效

## 这个组件在项目中解决什么问题

仓库准备切换发货查询规则并增加一个内部监听端口。配置检查通过、重载命令也返回成功，但监听端口已属于另一个本机进程，NGINX 仍使用旧配置。需要确认新连接实际拿到新规则，而不是把发出重载信号当成发版成功。

## 怎么使用

1. 在隔离实例里让旧配置报告一个可辨认的版本；真实业务也可以核对返回字段和件数，而不只看 HTTP 200。
2. 候选配置保留旧监听，添加新监听并切换路由目标。先运行 `nginx -t`，再用同一配置和前缀发出 `nginx -s reload`。检查 master 的错误日志，并用**新 TCP 连接**探测旧地址和新增地址。
3. 只有两处都返回预期业务结果才认定切换完成。若绑定失败，应查明哪个服务管理该端口并协商修复或改端口，不要直接停止未知进程。本例只释放自己创建的测试 socket，随后重载原候选文件。

关键部分是让两个监听由同一配置管理，并使业务响应能区分 `v1` / `v2`：

```nginx
server {
    listen 127.0.0.1:8081;
    listen 127.0.0.1:8082;
    root v2;
}
```

从仓库根目录运行，需要 Linux/POSIX、NGINX 和 Python 3，无第三方 Python 依赖。脚本自行选用回环端口和独立配置，所有操作只针对它启动的 master：

```sh
nginx -v
NGINX_BIN=nginx python3 -B labs/nginx-shipment-reload-confirmation/verify.py
```

| 验收点 | 实测 |
| --- | --- |
| 切换前，新连接 | 200，运单 `000021`，4 件，`v1` |
| 第二端口被本例占用 | `-t` 和 `-s reload` 都返回 0，master 最终报告 `still could not bind()` |
| 失败后，原端口的新连接 | 仍为 200，运单 `000021`，4 件，`v1` |
| 释放本例 socket 并重载完全相同的候选配置 | 原、新两个端口上的新连接都返回相同运单、7 件、`v2` |

实际环境为 NGINX 1.28.0、Debian 13 x86_64、CPython 3.12.16。NGINX 真实提供两版静态 JSON，Python 只驱动测试并占用第二个监听；未验证 systemd、TLS、Kubernetes、外部上游或另一个 NGINX 版本。不是所有配置错误都能通过 `-t`。

参考：[NGINX 官方重载说明](https://nginx.org/en/docs/control.html#reconfiguration) · [命令选项](https://nginx.org/en/docs/switches.html) · [1.28.0 监听实现](https://github.com/nginx/nginx/blob/release-1.28.0/src/core/ngx_connection.c)
