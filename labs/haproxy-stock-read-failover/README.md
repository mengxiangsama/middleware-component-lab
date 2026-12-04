# HAProxy：仅在库存只读副本可用时接管

## 这个组件在项目中解决什么问题

仓库库存查询平时全部走主服务，准备一个只读备用节点。主服务不可用时，如果备用节点仍落后，就不该返回旧库存；如果它已经追上，则自动接管查询。HAProxy 负责按 HTTP 就绪状态和主备优先级路由，库存服务负责判断自己是否已达到可接受的版本。

## 怎么使用

1. 让两台库存查询服务各自提供 `/ready`。演示设定至少达到库存版本 17 才可用。实际项目应根据复制位置、滞后时间或业务水位判断，而不是把真实阈值写死为示例数字。
2. 在 [HAProxy 配置](haproxy.cfg.template)中用 `http-check expect status 200` 检查该路径；只有备用服务器标记为 `backup`，主服务健康时不会分给它。实验的 `fall 2 / rise 2` 让连续失败或成功两次后切换状态；真实检查间隔和恢复阈值按服务抖动与 SLA 调整。
3. GET 库存通过路由后核对版本和业务库存值；两台都未就绪时系统暂时返回 503。有些业务可以显式返回带时间标记的旧库存，但不能悄悄把旧值当当前可售。此主备规则仅适用于已约定的只读路径，不意味写请求安全切换。

从仓库根目录执行，需要 Python 3 与 HAProxy：

```sh
python3 -B labs/haproxy-stock-read-failover/verify.py --haproxy /path/to/haproxy
```

复现本次实验可用以下官方源码；实际部署应采用仍受支持的修补版本：

```sh
git clone --depth 1 --branch v3.2.0 https://github.com/haproxy/haproxy.git /tmp/haproxy-stock-lab
make -C /tmp/haproxy-stock-lab -j4 TARGET=linux-glibc
python3 -B labs/haproxy-stock-read-failover/verify.py --haproxy /tmp/haproxy-stock-lab/haproxy
```

| 状态 | 实际查询 |
| --- | --- |
| 主备均健康 | 连续读只到主服务；版本 17、库存 6 |
| 主服务不可用、备用还是版本 16 | HAProxy 返回 503 |
| 备用达到版本 17 而主服务仍不可用 | 走备用；版本 17、库存 6 |
| 主服务恢复就绪 | 新查询重新走主服务 |

Debian 13 x86_64、CPython 3.12.16、从官方源码构建的 HAProxy 3.2.0，使用两个真实 HTTP 回环上游。副本版本变化由测试数据控制；未联调数据库复制、写入、生产 TLS 或已有连接切换。

参考：[HAProxy 官方配置指南](https://docs.haproxy.org/3.2/configuration.html#5.2-backup) · [官方 Git 源码](https://github.com/haproxy/haproxy/tree/v3.2.0)
