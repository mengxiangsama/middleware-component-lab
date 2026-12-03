# Psycopg 3 + PostgreSQL：发货事件分批走 Pipeline

发货服务要把多条状态事件写入 PostgreSQL 时，可以用 Psycopg 的 Pipeline 模式连续发送数条带参数的 SQL，再集中读取服务器结果。这样能减少客户端等待每条响应的往返开销，特别适合网络延迟较高、语句执行较快的场景。PostgreSQL 仍按发送顺序处理语句。

## 接入项目

1. 使用 Psycopg 3 和支持 Pipeline 的 libpq。启动时可用 `psycopg.capabilities.has_pipeline()` 检查客户端支持情况。
2. 在 `with conn.pipeline() as pipeline` 中逐条排入带参数的写入，然后调用 `pipeline.sync()`。示例用 `autocommit=True`，将每组写入放在两个同步点之间，服务器按一个隐式事务处理。
3. 处理执行语句或同步时暴露的数据库异常。批次内发生唯一键冲突时，服务器回滚同步点之后已执行的写入，并跳过同组后面的指令。收到下一个 Sync 后，程序可继续发送下一组。
4. 单独调用一次 `executemany()` 时，Psycopg 已在内部使用 Pipeline。显式 Pipeline 适合需要编排多条语句或自行设置同步点的流程。

## 本地验证

实测使用 PostgreSQL 19.0（官方 Alpine 镜像）、Python 3.13.7、Psycopg 3.3.9 和 libpq 18.6。脚本只把 PostgreSQL 暴露在 `127.0.0.1` 的随机端口，数据放在临时内存文件系统，结束时移除容器。

```bash
cd labs/psycopg-pipeline-shipment-batches
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt
./run.sh
```

| 验证步骤 | 实测结果 |
| --- | --- |
| 首批写入并同步 | `shipment-101` 和 `shipment-102` 提交 |
| 下一批写入 `103`、重复的 `101` 和 `104` | 重复键返回 SQLSTATE `23505`，`103` 回滚，`104` 被跳过 |
| 同一条连接在 Sync 后写入 `105` | 写入成功，另一条连接读到的发货单为 `101`、`102`、`105` |

测试还核对这三条记录的数据库自增序号为 `1`、`2`、`5`。失败批次中，`103` 的写入和重复写入 `101` 的尝试消耗了序号 `3` 和 `4`。排在后面的 `104` 被跳过，因此序号 `5` 由恢复后写入的 `105` 使用。

## 官方参考

- [Psycopg 3 Pipeline Mode](https://www.psycopg.org/psycopg3/docs/advanced/pipeline.html)
- [PostgreSQL libpq Pipeline Mode](https://www.postgresql.org/docs/19/libpq-pipeline-mode.html)
- [PostgreSQL Docker 官方镜像源码](https://github.com/docker-library/postgres)
