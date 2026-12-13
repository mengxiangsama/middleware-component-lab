# 仓区配额热更新：错误配置不能覆盖上一次有效值

**解决什么业务问题？** 东仓的设备一次只允许拣货 12 件；全局默认 80 件。若东仓配置没挂载、没写配额，或者 YAML 中误写了第二个东仓条目，发布后不能把实际配额变大。

**建议怎么使用？** 配额由运营后台写同一 MySQL 时，用整版事务发布，切换活动版本后每个请求固定读一版。若仅通过文件部署，在独立对象中解析并校验，成功才替换活动配额。两种方式都不允许缺仓时回退到默认 80；无合法旧值时停止接单。

| 方案 | 适用条件 | 已验证的边界 |
| --- | --- | --- |
| [MySQL InnoDB 固定版本](../../labs/mysql-warehouse-quota-revision/README.md) | 已用同一 MySQL 管理多仓配置，发布和读取需要避免混搭 | 真实写入、提交前回滚、过期编辑拒绝和跨发布固定版本；不要求引入配置中心 |
| [ConfigParser 单独校验每个必填层](../../labs/configparser-picker-required-layer/README.md) | 已用 INI 区分全局基线和各仓必填覆盖 | 按路径打开默认层和本仓层；各自校验显式整数，无 `[DEFAULT]` 继承 |
| [PyYAML 解析时拒绝重复键](../../labs/pyyaml-warehouse-quota/README.md) | 已用单份 YAML 存多个仓的配额 | 严格 SafeLoader 拒绝重复仓键、别名、合并键和布尔配额；不是多层覆盖工具 |

## 在项目中接入

运营发布 → 校验完整仓清单 → 同一 MySQL 事务插入版本和配额明细、切换活动指针 → 调度入口只取一次版本，再按该版本查询。后台对过期编辑提示重新加载；保留旧版本供在途请求。落地见 [最小表结构](../../labs/mysql-warehouse-quota-revision/schema.sql)、[发布和读取说明](../../labs/mysql-warehouse-quota-revision/README.md)与[运行代码](../../labs/mysql-warehouse-quota-revision/verify.py)。

配置文件 → 新解析器／新对象 → 校验仓 ID、必填字段与业务范围 → 发布完整快照 → 拣货或发货入口取本仓配额。不要在请求里读一半旧配置、一半新配置。重载失败时日志注明仓区和文件位置，不打印原始配置；多线程发布及多文件版本一致性需要另验。

INI 最小样例：用 Python 3.12 标准库。将默认文件的 `[picker]` / `max_units=80` 与东仓文件的 `[picker]` / `max_units=12` 分开交给 [解析函数](../../labs/configparser-picker-required-layer/verify.py)；每层用 `open` 和 `read_file`，本例限制 1–100。用仓区值替换活动配额，不更新原解析器。

YAML 替代：在虚拟环境用仓库 [requirements](../../labs/pyyaml-warehouse-quota/requirements.txt) 安装 PyYAML，将 `warehouses: {east: 2}` 交给 [严格读取函数](../../labs/pyyaml-warehouse-quota/quota.py)。在把配额交给发货入口前加载整个映射；出错不更新活动值。不要把重复键解释成覆盖约定。

```sh
sh labs/mysql-warehouse-quota-revision/verify.sh
python3 -B labs/configparser-picker-required-layer/verify.py
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
```

## 证据与限制

2026-12-09，Debian 13 x86_64，MySQL 8.0.46 InnoDB 与 PyMySQL 1.1.2。旧版 12/30、新版 18/24；不固定版本跨发布读成 12/24，固定后旧请求仍是 12/30。候选切换未提交时外部不可见，故意回滚无残留；第二位管理员持过期版本等待发版锁后被拒绝。未验 Java Mapper、线上派单、读副本、跨库、旧版回收或文件热更新。

2026-12-08，Debian 13 x86_64，CPython 3.12.16；两个示例独立复跑。INI 的普通读法在缺文件、缺字段时取到 80，坏文件报错后解析器中已是 40；严格方案五次失败都保留 12，修正后才变 18。PyYAML 6.0.3 四项测试通过：普通解析重复东仓得 50，严格方案拒绝，保留原配额 2。没有验证真实仓库、配置中心、挂载切换或多线程热更新；两种格式是替代方案，不是组合联调。

官方资料：[Python 3.12 ConfigParser](https://docs.python.org/3.12/library/configparser.html) · [CPython 测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_configparser.py) · [PyYAML 6.0.3 构造器](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py)。[返回场景索引](README.md) · [组件目录](../components/README.md) · [维护记录](../maintenance-log.md)

<a id="retention"></a>

## 拣货请求还在用旧配额，什么时候能回收？

若一次 SQL 能取齐配额，把这份快照留在请求中即可。确实需要跨连接逐步读时，先登记原尝试的版本引用。等最后一条引用经过确认并关闭，再删符合保留要求的非活动旧版；关闭未提交或回滚都继续保留。引用缺失时不回退到默认大配额，也不替换本次版本。

[MySQL 回收并发实测](../../labs/mysql-warehouse-quota-revision/README.md#retention) · [引用表](../../labs/mysql-warehouse-quota-revision/retention.sql) · [验证代码](../../labs/mysql-warehouse-quota-revision/verify_retention.py)。验证两连接读 12/30 和 18/24、真实争锁与终结后拒绝旧标识；不是掉电恢复、只读副本或实际派单验证。

<a id="dispatch-recovery"></a>

## 进程退出后留下引用，先按原尝试查终态

同库派单已提交结果和终态时，恢复器核对原尝试及原版本后关闭引用；若终态未提交或缺证据，保留原版，业务恢复仍沿用当时的配额，不因为进程不在或过了 TTL 就删除。只有最后一个引用关闭且版本不是活动版，才按回收规则删除。

[MySQL＋独立子进程实测](../../labs/mysql-warehouse-quota-revision/README.md#dispatch-recovery) · [表结构](../../labs/mysql-warehouse-quota-revision/dispatch-recovery.sql) · [完整断言](../../labs/mysql-warehouse-quota-revision/verify_dispatch_recovery.py)：在同库终态提交前后分别强停，旧版分别保留和释放。不是实际 WMS/承运商终态判断或 MySQL 服务器故障恢复。
