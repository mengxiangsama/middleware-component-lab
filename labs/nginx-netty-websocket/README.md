# NGINX 代理 Netty WebSocket 并摘除后端

## 解决什么问题

订单页用 WebSocket 查询发货进度。部署多个 Netty 实例后，NGINX 统一接收握手，把新连接分配到各实例。发布时可先将某个后端从新请求中摘除，让已有连接继续收发，再停掉该实例。

这个实验复用 [Netty WebSocket 回显示例](../netty-websocket/README.md) 的同一个可执行 JAR，启动 A、B 两个进程。客户端经过 NGINX 连到后端后发送文本，Netty 原样回传。NGINX 在握手响应里附加实验用标记，便于核对每条连接的去向。

## 怎么使用

1. 将两台 WebSocket 服务登记为上游。在 `http` 块里用 `map` 根据请求是否包含 `Upgrade` 设置 `Connection`。把下面的 `location` 放进服务入口的 `server` 块。HTTP/1.1 升级需要将这两个头转给上游。上游返回 `101` 后，NGINX 在同一条代理连接上转发双向数据。[NGINX WebSocket 代理](https://nginx.org/en/docs/http/websocket.html)

   ```nginx
   map $http_upgrade $connection_upgrade {
       default upgrade;
       '' close;
   }

   upstream netty_websocket {
       server 127.0.0.1:8091;
       server 127.0.0.1:8092;
   }

   # Put this location inside the server block.
   location = /ws {
       proxy_pass http://netty_websocket;
       proxy_http_version 1.1;
       proxy_set_header Upgrade $http_upgrade;
       proxy_set_header Connection $connection_upgrade;
       proxy_read_timeout 60s;
   }
   ```

2. 准备下线 A 时，将第一条上游配置改为 `server 127.0.0.1:8091 down;`。在同一实例上执行 `nginx -t && nginx -s reload`。新 worker 只向可用的 B 分配新连接，旧 worker 继续服务已建立的连接。验证旧连接结束再停 A。线上空闲连接的等待时间按心跳间隔配置，`proxy_read_timeout` 衡量两次上游读取之间的间隔。[上游参数](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#server) · [平滑重载](https://nginx.org/en/docs/control.html#reconfiguration) · [读取超时](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_read_timeout)

## 本地验证

需要 JDK 17+、Python 3.10+ 和带 HTTP 代理模块的 NGINX。从仓库根目录运行，替换 `--nginx` 为实际路径。

```sh
./mvnw -B -ntp -f labs/netty-websocket/pom.xml clean verify

client_env=$(mktemp -d "${TMPDIR:-/tmp}/nginx-netty-client.XXXXXX")
python3 -m venv "$client_env"
"$client_env/bin/python" -m pip install 'websockets==16.0'
"$client_env/bin/python" labs/nginx-netty-websocket/verify.py --nginx /absolute/path/to/nginx
```

也可下载 [NGINX 1.30.8 官方源码](https://nginx.org/download/nginx-1.30.8.tar.gz)，解压后运行 `./configure --without-http_rewrite_module --without-http_gzip_module` 和 `make -j2`，将 `objs/nginx` 的绝对路径传给脚本。脚本使用回环地址、临时端口和独立配置，完成后关闭服务与连接。[实验配置](nginx.conf.in) · [Netty 4.2.21.Final](https://netty.io/news/2026/11/16/4-2-21-Final.html)

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16、NGINX 1.30.8、Python 3.13.7 和 websockets 16.0 上实测。

| 操作 | 核对结果 |
| --- | --- |
| 建立两条连接 | 两次握手均返回 `101`，分别到达 A 和 B，中文文本均原样返回。 |
| 标记 A 为 `down`，校验配置并重载 | 待新配置生效后，连续建立三条连接。三次握手均返回 `101`，全部由 B 回显。 |
| 继续使用此前连到 A 的连接 | 同一条连接仍收到新的回显，A 可等待旧连接结束。 |

实验只做平滑摘除。后端异常退出时，应用需要在新连接上处理重连和业务状态恢复。
