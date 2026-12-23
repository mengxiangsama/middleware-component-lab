# 发货 CDC 行镜像验收

- 日期：2026-12-23，北京时间 21:00 轮。
- 环境：OpenAI 托管 Linux x86_64，Bash 5.2.37、Python 3.12.16，MySQL Community Server 与 mysqlbinlog 均为 8.0.46；单进程、回环 TCP、合成发货表。
- 运行：官方 Linux glibc 2.17 x86_64 minimal（使用独立解包的兼容库），按 [README](README.md#最小复现) 设置 `MYSQL_HOME_DIR` 和私有 `LAB_DIR`，运行 `bash labs/mysql-shipment-row-image/run.sh`。退出码 0。
- 断言：每种镜像恰好三次已提交 UPDATE，完整核对前后镜像、缺列位置和 NULL，最后查两份数据库行。对照验证：

```text
MINIMAL rev=2: missing old status and tracking; reject snapshot
MINIMAL rev=3: tracking explicitly NULL (not omitted)
FULL rev=2: event=(shipment=2, rev=2, tracking=881234)
latest: rev=4, tracking=NULL, not equivalent to the original event
rollback: no rev=5 in either log
```

未验证真实 Canal、RocketMQ、下游 ACK、部署参数变更、变更表结构或线上历史补数；事件构造验证仅覆盖该表的诊断样本。
