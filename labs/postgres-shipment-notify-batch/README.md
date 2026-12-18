# PostgreSQL：发货通知合并时按待办表补齐，不按通知条数处理

## 这个组件在项目中解决什么问题

仓库一次提交三票待发货，同一事务里三次发出相同的 `shipment_ready_batch / wake` 通知。PostgreSQL 会把这类重复通知合并。若工作者收到一次就只处理一票，剩下两票不会自动变成新通知。另一个工作者短暂锁住某票时，「本次没抢到」也不能认为队列已清空。

## 怎么使用

1. 业务和待办同事务入库；用 `SELECT pg_notify('shipment_ready_batch','wake')` 作为加速信号，不把它当持久消息。相同 channel 与 payload 在同一事务可能合并。即使改成逐票 ID，监听断线也不会补发历史通知。
2. 工作者用独立连接先完成 `LISTEN shipment_ready_batch` 并提交注册，再扫描未完成待办。收到通知、启动或重新连接、定时补扫，都走同样的领取入口。
3. [SQL](drain.sql)按主键顺序限制批量大小，用 `FOR UPDATE SKIP LOCKED` 跳过正被处理的记录，在同一语句更新待办并写**本库**回执。每次唤醒处理多个短批，控制单批大小和每次处理上限；即使某次结果为空也定时补扫，不删未确认记录。若要向真实承运商发送，另持久化尝试号、结果与重试策略，不能把外部副作用塞进此示例的已完成标记。
4. 已用 PostgreSQL 时适合低延迟唤醒加定期补扫。已有 MySQL 而不需要 PostgreSQL 通知，可直接使用[持久 Outbox 与轮询](../../docs/scenarios/shipment-outbox-event.md)，不为通知跨库；独立服务要可靠回放时选持久消息或 CDC。

## 运行与证据

普通用户、Python 3、curl、unzip、tar/xz；需要下载网络。脚本校验 PostgreSQL 17.8 发行包并启动临时回环实例，以及独立的 psycopg 3.3.2：

```sh
sh labs/postgres-shipment-notify-batch/verify.sh
```

在 Debian 13.7 x86_64 / CPython 3.12.16 / PostgreSQL 17.8 / psycopg 3.3.2 两次运行：

- 提交前，另一个连接看不到待办且收不到通知；一次提交三票只收到一个 `wake`。错误按一次通知处理一票，留 102、103；同次唤醒继续扫后两票都有回执。
- 104 被另一个事务锁住时跳过它并提交 105，后续领取查空却仍有待办 104。释放后没有新通知，定时补扫路径补上 104。
- 五个原运单各一条、本库回执件数为 2、3、1、4、5，重复扫不加行。未连接真实消息、承运商、生产多机或规模测试。

[运行断言](verify.py) · [PostgreSQL NOTIFY](https://www.postgresql.org/docs/17/sql-notify.html) · [锁子句](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE) · [官方异步通知测试](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/async.sql)。
