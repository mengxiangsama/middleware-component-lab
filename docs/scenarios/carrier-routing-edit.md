# 修改配送时限后，为什么备用仓开关也被改了？

## 解决什么业务问题？

东仓高优先级订单的配送时限原为 3 天。甲打开备用仓，乙在早先打开的页面把时限改成 5 天。乙提交整份旧配置可能关闭备用仓。也可能只改了内存中的嵌套字典，接单服务仍读到 3 天。验收要用独立会话读回两个字段。编辑和接单分属不同进程时查[通知与重连](#pg-notify)。若数据库正确但接单仍读旧值，查[路由缓存刷新](#route-cache)。

## 建议怎么使用？

- 确实只有一个编辑者时，[复制后替换 JSON](../../labs/sqlalchemy-carrier-nested-config/verify.py)即可解决嵌套修改未被跟踪的问题。2026-12-08 在 Debian 13、Python 3.12.16、SQLAlchemy 2.1.9 实测，2026-12-28 本机回归通过。它不处理多人竞争。
- 多人或多标签页编辑时，推荐[页面原版本加 ORM 版本列](../../labs/sqlalchemy-carrier-nested-config/edit.py)。读取接口返回配置和版本。保存时按仓库鉴权，先比页面版本，再复制当前配置，只改目标字段。SQLAlchemy 在 flush 时为单行更新附加版本条件。代价是同一行不同字段也要重新确认。

## 接入与核对

在后台保存接口调用 stage_edit，提交后再让派单端读取。需要 SQLAlchemy 2.1.9、SQLite 和非空 revision 列。[安装、迁移前提与事务示例](../../labs/sqlalchemy-carrier-nested-config/README.md#revision)。从仓库根在已安装依赖的环境运行

~~~sh
python3 -B labs/sqlalchemy-carrier-nested-config/verify.py
python3 -B labs/sqlalchemy-carrier-nested-config/verify_edit.py
~~~

2026-12-28，macOS arm64、Python 3.13.7、SQLAlchemy 2.1.9、SQLite 3.50.4。[双会话实测](../../labs/sqlalchemy-carrier-nested-config/verify_edit.py)旧表单被拒，重读确认后第 3 版为 5 天且备用仓开启。提交前又有写入时，过期操作回滚，另一人的关闭操作保留。再次确认后第 5 版为 8 天且备用仓关闭。

回包丢失先重读，冲突不自动换版本重试。错误配置已经提交时，核对历史后以当前版本发起纠正，基础版本示例没有审计历史或自动补偿。未验证实际派单、缓存失效或生产库。多仓额度整版切换另查[仓区配额](warehouse-quota-reload.md)。

<a id="receipt"></a>
## 配送时限保存回包丢失，后来又有人改过，怎么证明第一次是否成功？

只关心现值时重读即可。需要确认责任人和原结果时，在所有保存入口用[带回执的事务](../../labs/sqlalchemy-carrier-nested-config/audit.py)替代直接提交。按路由和请求号查原版本，当前值另读。代价是额外写表和保留历史。配置与回执必须在同一库提交，不能用异步日志替代。

按[依赖与回执核对步骤](../../labs/sqlalchemy-carrier-nested-config/README.md#receipt)准备环境，再运行 [verify_audit.py](../../labs/sqlalchemy-carrier-nested-config/verify_audit.py)。2026-12-29 本机 SQLAlchemy 2.1.9 和 SQLite 3.50.4 实测配送配置审计失败回滚到第 1 版，重试成功。乙再改成 8 天后，甲的重放仍返回第 2 版，当前第 3 版不变。不同操作者不能沿用原号。并发抢同号见[双击保存](#parallel)，未验生产权限。

<a id="parallel"></a>
## 配送时限双击提交版本冲突，怎么判断是不是同一次保存？

配送配置同号并发保存时，两边可能都在回执写入前查到空结果。保存接口使用 [save](../../labs/sqlalchemy-carrier-nested-config/audit.py)。遇到版本冲突，先回滚再开新会话查回执。路由、请求号、操作者、原版本和改动都相同才返回已提交的版号。无回执时让用户重读确认，不能自动改成当前版本重试。若每次点击各自生成编号，只能按两个独立编辑处理。

[两连接竞争测试](../../labs/sqlalchemy-carrier-nested-config/verify_parallel.py) · [运行与计数核对](../../labs/sqlalchemy-carrier-nested-config/README.md#parallel)。2026-12-29，SQLAlchemy 2.1.9、SQLite 3.50.4。两轮各 20 次竞争，完全相同的请求都收到第 2 版，每条路由只增加一份回执。未验证生产数据库隔离和线上鉴权。

<a id="route-cache"></a>
## 已经保存成 5 天，为什么接单还是 3 天？

先用独立会话读库。库内仍是 3 天时排查嵌套更新与回滚。若库内是 5 天、旧查询却在提交后才返回，单纯清缓存仍可能写回 3 天。编辑和接单共用一个进程、允许短暂旧读时，用 [RouteCache](../../labs/sqlalchemy-carrier-nested-config/route_cache.py) 记录最低可用版本，提交后拒绝较旧回填，漏通知靠固定有效期重读。不能容忍旧读时，接单直接在业务事务内复核当前版本。

[线程竞争与过期测试](../../labs/sqlalchemy-carrier-nested-config/verify_cache.py) · [2026-12-30 SQLAlchemy 2.1.9、SQLite 3.50.4 运行记录](../../labs/sqlalchemy-carrier-nested-config/README.md#route-cache)。未验跨节点通知。

<a id="pg-notify"></a>
## 配送配置跨进程刷新，断线漏通知怎么办？

编辑和接单共用 PostgreSQL、只需要最新值时，编辑事务通过触发器通知接单进程。每次先订阅再读当前版本，之后收到通知或等到超时都回查数据库。版本升高时复用[本地缓存](#route-cache)重新加载。断线重连后先完成补读再接单。低频且可等到过期时，只用本地有效期更简单。要求逐版审计时保留持久回执，不能靠通知追溯历史。

[触发器与订阅](../../labs/sqlalchemy-carrier-nested-config/notify_routes.py) · [双进程验证](../../labs/sqlalchemy-carrier-nested-config/verify_notify.py) · [2026-12-30 PostgreSQL 17.8 命令与证据](../../labs/sqlalchemy-carrier-nested-config/README.md#pg-notify)。仅同机两个进程，未测跨主机故障切换。
