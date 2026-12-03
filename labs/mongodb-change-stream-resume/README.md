# MongoDB Change Stream 恢复订单状态投影

## 在项目中解决什么问题

订单服务把状态写入 MongoDB 的 `orders` 集合，发货看板从独立的 `order_status_projection` 集合读取状态。看板消费者重启期间，订单服务仍可写入变化。MongoDB Change Stream 提供有序的状态事件，消费者持久化最后一条已处理事件的恢复令牌，重启后从该位置接着更新投影。[MongoDB Change Streams](https://www.mongodb.com/docs/v8.0/changeStreams/)

本例使用副本集记录和读取变化，PyMongo 打开监听游标，消费者用事件的 `documentKey._id` 找到对应投影，并以 `updateDescription.updatedFields.status` 应用此次变更。[PyMongo Change Streams](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/monitoring-and-logging/change-streams/)

## 怎么使用

1. 在副本集或分片集群中对订单集合调用 `watch(pipeline)`。实验的管道筛选 `operationType=update` 且状态字段发生变化的事件。对历史中的状态修改读取事件自带的字段变化，依次应用 `PACKED` 和 `SHIPPED`。[Update Change Event](https://www.mongodb.com/docs/v8.0/reference/change-events/update/)
2. 投影更新成功后，用 BSON Extended JSON 保存事件自身的 `_id`。保留令牌完整结构，复制到新进程的检查点文件或把它放入持久存储。
3. 重启时读取检查点，用原来的管道和选项调用 `watch(pipeline, resume_after=token)`，从该事件之后继续读取。实验先保存 `PAID` 的令牌并退出第一个消费者，再写入 `PACKED`、备注和 `SHIPPED`，最后启动第二个消费者。[恢复令牌与续读](https://www.mongodb.com/docs/v8.0/changeStreams/#resume-a-change-stream)

检查点所指的历史仍需保留在 oplog 中。应用需要考虑更新投影后、保存令牌前退出的情况，可按事件标识去重或让投影更新幂等。生产权限和认证按部署环境配置。[变更流权限](https://www.mongodb.com/docs/v8.0/changeStreams/#access-control)

## 怎么运行和验证

在仓库根目录执行。准备 Python 3.13 和对应平台的 MongoDB Community Server 8.0.38 压缩包，解压后填写 `bin/mongod` 的绝对路径。脚本启动单节点副本集，随机选择回环端口，并在结束时停止进程、移除临时数据目录。[MongoDB Community Server 下载](https://www.mongodb.com/try/download/community) · [测试副本集配置](https://www.mongodb.com/docs/v8.0/tutorial/deploy-replica-set-for-testing/)

```sh
env_dir=$(mktemp -d)
trap 'rm -rf -- "$env_dir"' EXIT
python3 -m venv "$env_dir"
"$env_dir/bin/python" -m pip install -r labs/mongodb-change-stream-resume/requirements.txt
"$env_dir/bin/python" labs/mongodb-change-stream-resume/verify.py --mongod /absolute/path/to/bin/mongod
```

脚本启动两次独立的消费者进程。第一次更新投影为 `PAID` 后退出。消费者离线期间源订单变为 `SHIPPED`，投影仍是 `PAID`。第二次从磁盘读取令牌后，收到的状态依次为 `PACKED`、`SHIPPED`，最终只存在一条 `SHIPPED` 投影。

| 核对项 | 预期结果 |
| --- | --- |
| 重启前后的消费断点 | 恢复后的第一条事件为 `PACKED` |
| 备注字段更新 | 管道过滤此事件 |
| 最终投影 | `order-101 → SHIPPED` |
| 新检查点 | 令牌推进到最新已应用事件 |

本例在 macOS 26.5 ARM64 上用官方 MongoDB 8.0.38 和 PyMongo 4.20.2 实测通过。ARM64 压缩包通过官方 SHA-256 校验，校验值为 `5c372533187a7789b6b2f4d7856f0651557dfbed572dbe5f4c23f43578fc74df`。[MongoDB 8.0 发行说明](https://www.mongodb.com/docs/v8.0/release-notes/8.0/) · [macOS ARM64 压缩包](https://fastdl.mongodb.org/osx/mongodb-macos-arm64-8.0.38.tgz) · [官方校验值](https://fastdl.mongodb.org/osx/mongodb-macos-arm64-8.0.38.tgz.sha256) · [PyMongo 4.20.2](https://pypi.org/project/pymongo/4.20.2/)
