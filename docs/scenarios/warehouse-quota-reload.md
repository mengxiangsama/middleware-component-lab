# 仓区配额热更新：错误配置不能覆盖上一次有效值

**解决什么业务问题？** 东仓的设备一次只允许拣货 12 件；全局默认 80 件。若东仓配置没挂载、没写配额，或者 YAML 中误写了第二个东仓条目，发布后不能把实际配额变大。

**建议怎么使用？** 先在独立对象里读全配置并校验，成功才替换活动配额。必填项不允许继承默认值；校验失败保留旧值并报错，冷启动且无合法旧值时停止接单，而不是回退到 80。

| 方案 | 适用条件 | 已验证的边界 |
| --- | --- | --- |
| [ConfigParser 单独校验每个必填层](../../labs/configparser-picker-required-layer/README.md) | 已用 INI 区分全局基线和各仓必填覆盖 | 按路径打开默认层和本仓层；各自校验显式整数，无 `[DEFAULT]` 继承 |
| [PyYAML 解析时拒绝重复键](../../labs/pyyaml-warehouse-quota/README.md) | 已用单份 YAML 存多个仓的配额 | 严格 SafeLoader 拒绝重复仓键、别名、合并键和布尔配额；不是多层覆盖工具 |

## 在项目中接入

配置文件 → 新解析器／新对象 → 校验仓 ID、必填字段与业务范围 → 发布完整快照 → 拣货或发货入口取本仓配额。不要在请求里读一半旧配置、一半新配置。重载失败时日志注明仓区和文件位置，不打印原始配置；多线程发布及多文件版本一致性需要另验。

INI 最小样例：用 Python 3.12 标准库。将默认文件的 `[picker]` / `max_units=80` 与东仓文件的 `[picker]` / `max_units=12` 分开交给 [解析函数](../../labs/configparser-picker-required-layer/verify.py)；每层用 `open` 和 `read_file`，本例限制 1–100。用仓区值替换活动配额，不更新原解析器。

YAML 替代：在虚拟环境用仓库 [requirements](../../labs/pyyaml-warehouse-quota/requirements.txt) 安装 PyYAML，将 `warehouses: {east: 2}` 交给 [严格读取函数](../../labs/pyyaml-warehouse-quota/quota.py)。在把配额交给发货入口前加载整个映射；出错不更新活动值。不要把重复键解释成覆盖约定。

```sh
python3 -B labs/configparser-picker-required-layer/verify.py
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
```

## 证据与限制

2026-12-08，Debian 13 x86_64，CPython 3.12.16；两个示例独立复跑。INI 的普通读法在缺文件、缺字段时取到 80，坏文件报错后解析器中已是 40；严格方案五次失败都保留 12，修正后才变 18。PyYAML 6.0.3 四项测试通过：普通解析重复东仓得 50，严格方案拒绝，保留原配额 2。没有验证真实仓库、配置中心、挂载切换或多线程热更新；两种格式是替代方案，不是组合联调。

官方资料：[Python 3.12 ConfigParser](https://docs.python.org/3.12/library/configparser.html) · [CPython 测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_configparser.py) · [PyYAML 6.0.3 构造器](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py)。[返回场景索引](README.md) · [组件目录](../components/README.md) · [维护记录](../maintenance-log.md)
