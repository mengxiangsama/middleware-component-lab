# 修改配送时限后，为什么备用仓开关也被改了？

## 解决什么业务问题？

东仓高优先级订单的配送时限原为 3 天。甲打开备用仓，乙在早先打开的页面把时限改成 5 天。乙提交整份旧配置可能关闭备用仓。也可能只改了内存中的嵌套字典，接单服务仍读到 3 天。验收要用独立会话读回两个字段。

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

按[依赖与回执核对步骤](../../labs/sqlalchemy-carrier-nested-config/README.md#receipt)准备环境，再运行 [verify_audit.py](../../labs/sqlalchemy-carrier-nested-config/verify_audit.py)。2026-12-29 本机 SQLAlchemy 2.1.9 和 SQLite 3.50.4 实测配送配置审计失败回滚到第 1 版，重试成功。乙再改成 8 天后，甲的重放仍返回第 2 版，当前第 3 版不变。不同操作者不能沿用原号。未验并发抢同号或生产权限。
