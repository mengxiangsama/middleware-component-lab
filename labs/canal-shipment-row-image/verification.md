# Canal TCP 发货行镜像验证

- 2026-12-23 北京时间 22:00；OpenAI 托管 Linux x86_64，仅回环网络。MySQL Community 8.0.46、Canal deployer/client 1.1.8、OpenJDK 21.0.13.1、Python 3.12.16。
- 使用官方 MySQL minimal 包、独立兼容库，Canal deployer 来自 GitHub release，Java 客户端 JAR 来自 Maven Central。按 [README](README.md#复现) 运行 `bash labs/canal-shipment-row-image/run.sh`，退出 0。
- 以下是本机客户端真实收到的代表性 UPDATE 和断言。分别出现修订 2、3、4，客户端没有收到已回滚的修订 5。事后查询两行均为状态 30、NULL 运单、修订 4。

```text
1:2 before={id=1} after={status_code=20, rev=2}
1:3 before={id=1} after={tracking_no=null, rev=3}
2:2 before={id=2, status_code=10, tracking_no=881234, rev=1} after={id=2, status_code=20, tracking_no=881234, rev=2}
2:3 before={id=2, status_code=20, tracking_no=881234, rev=2} after={id=2, status_code=20, tracking_no=null, rev=3}
PASS: Canal TCP omitted != SQL NULL; historical event=2:2:881234; six committed updates only
```

未联调 MQ、Flat JSON、实际业务写库、故障恢复、RDS 和 Canal 高可用；该验证只证明 TCP Protobuf 客户端可以保留缺列与显式 SQL NULL 的区别并从 FULL 构造样本事件。
