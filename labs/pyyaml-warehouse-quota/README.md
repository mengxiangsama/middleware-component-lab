# PyYAML 阻止重复仓库键覆盖并发配额

## 这个组件在项目中解决什么问题

发货服务从 YAML 读取每个仓库的并发额度。手工加了一行相同的东仓键，普通加载在本实验中保留后一个值，原本的 2 悄悄变成 50。对文件解析本身加入重复键检查，才能在配置映射覆盖之前发现错误。

预期是在配置发布或重载时拒绝整份坏文件，并能指出重复键的行。调用方保留上一份有效额度。两仓文件分开发、一次拣货要读同一版时，见[发布清单和请求快照](#yaml-file-release)。

## 怎么使用

1. 准备 Python 3.9+，在虚拟环境安装 `python -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt`。示例只支持 `warehouses:` 下的字符串仓库键和无前导零的正十进制整数配额。
2. 用 [StrictConfigLoader](quota.py) 继承 `yaml.SafeLoader`，在构建映射时检查每个已解析键是否重复，再装配业务类型。不要用不受限的对象构造 Loader。这个配置子集不支持别名和合并键；若需要覆盖机制，应另行定义并测试优先级。
3. 入口先获得完整的解析、校验结果，再替换活动配置。对 `on` 等在此版本可能被当作布尔值的仓库名，加引号；`true` 不接受为整数额度。生产可在日志里输出文件位置及错误，不把保密配置整份打印出来。

```sh
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、PyYAML 6.0.3。用临时 YAML 文件解析，不修改 Helm 或生产配置。

| 场景 | 实测结果 |
| --- | --- |
| 东仓写两次，2 后接 50 | 普通 `safe_load` 得到 50；严格加载拒绝第 3 行，原来生效的 2 保留 |
| 未加引号的 `on` 与带引号的 `"on"` | 前者拒绝非字符串键，后者正常 |
| 别名、合并键、布尔配额 | 分别被拒绝 |

本例不是通用 YAML linter，也不改变其他库或 Kubernetes 的 YAML 解析策略。配置文件仍需限制来源、大小和权限。

- [PyYAML 官方文档](https://pyyaml.org/wiki/PyYAMLDocumentation) · [6.0.3 官方构造器源码](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py) · [YAML 规范映射](https://yaml.org/spec/1.2.2/#mapping)

<a id="yaml-file-release"></a>

## 东西仓分别发 YAML，怎样保证一次拣货只用一个版本？

**解决什么业务问题？** 东、西仓各有 40 件待拣，旧版一批最多拣 12 和 30 件，新版为 18 和 24 件。两个版本都只计划 42 件。单独替换东仓后，两份文件都能通过单文件校验，却会拼成 18 和 30 件，多出 6 件。即使整版替换成功，一次请求中重读活动值也可能拿到 12 和 24 件，少拣 6 件。

**建议怎么使用？** 只有一个可信发布者按序交付小文件、进程内多线程处理请求时，用[发布清单和只读快照](release.py)。如果能把配额放进一个文件，优先简化交付，仍需校验必填仓并固定本次请求读到的值。多名运营在同一数据库编辑时，优先比较[MySQL 事务发布](../mysql-warehouse-quota-revision/README.md)。这里算的是本批拣货上限，不扣库存。

### 发布、接入与恢复

1. 从业务规则取得必填仓 `east` 和 `west`。将已审批的两份 UTF-8 文件字节一起交给 `publish`。每份只允许对应仓，配额范围为 1–100。发布端从这批字节计算各自的 SHA-256，不能从正在改写的目录现凑清单。
2. `release.yaml` 含递增的正整数 `revision` 和按仓名索引的 `sha256`。发布端先与现有清单比较，拒绝回退和同号异内容。每个文件先写到同目录临时文件，再用 `os.replace` 替换。先写两仓，最后写清单。每次替换独立生效，中途可能只成功一部分。
3. 启动时及收到变更通知后调用 `Quotas.reload()`。先读一份清单，再逐份读取仓文件。对同一份字节核对摘要并交给[严格解析器](quota.py)，不按路径重新打开。校验成功后，在同一把进程内锁下比较当前版本并替换整份快照。迟到的旧版本和同号异内容均拒绝，完全相同则复用原对象。字节变化即便只改注释也需要新版本。
4. 调度入口只取一次 `snapshot()`，随请求传递。对各仓调用 `pick`，取待拣件数与上限中的较小值。未知仓直接报错。旧请求持有旧对象直至结束，快照中的映射没有暴露可写引用。
5. 读取或校验失败时捕获 `OSError`、`ValueError` 和 `yaml.YAMLError`，只报告文件名和失败类别，保留当前快照。冷启动无可用快照时停止接单。修复文件后再重载。发布中断时按审批结果重新交付整版，原清单和字节完全相同也能重写缺失文件。若新版已提交而要退回旧配额，使用更高版本重新发布旧值。

### 最小调用

在本实验目录用已安装依赖的 Python 运行以下片段，预期输出 `v1=12/30 v2=18/24`。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from release import Quotas, publish

with TemporaryDirectory(prefix="warehouse-demo-") as tmp:
    root = Path(tmp)
    publish(root, 1, {"east": b"warehouses: {east: 12}\n",
                      "west": b"warehouses: {west: 30}\n"})
    store = Quotas(root)
    store.reload()
    first = store.snapshot()
    east = first.pick("east", 40)

    publish(root, 2, {"east": b"warehouses: {east: 18}\n",
                      "west": b"warehouses: {west: 24}\n"})
    store.reload()
    second = store.snapshot()
    assert (east, first.pick("west", 40)) == (12, 30)
    assert (second.pick("east", 40), second.pick("west", 40)) == (18, 24)
    print("v1=12/30 v2=18/24")
```

### 复现与证据

从仓库根目录在独立 Python 环境运行。测试会创建和清理自己的临时目录。

```sh
python3 -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
```

2026-12-15 在 macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3 上，原有 4 项和[新增 7 项](test_release.py)均通过。用真实文件和线程事件固定读写顺序，另启动新进程读取完整旧目录。以下为测试输出。

```text
PASS decimal: ambiguous integer forms and revision rejected, active=12/30
PASS request: reread=12/24, pinned=12/30, new=18/24
PASS validation: missing, extra, misplaced, duplicate, invalid units/encoding rejected, active=12/30
PASS late reload: delayed v2 rejected, active=v3 9/21, new process accepted restored v1
PASS partial: separate files=18/30, active=12/30, cold blocked, repaired=18/24
PASS repair: west replace failed, manifest unchanged, original replayed, live and fresh=12/30
PASS replay: identical snapshot reused, same-version change rejected, unknown warehouse blocked
```

- 旧读取函数实测把 `1:20`、`012`、`0x50` 分别读成 80、10、80。现有单文件入口与多文件入口都收紧为无前导零的正十进制整数，版本号同样校验。升级前需检查旧写法。PyYAML 默认加载器不受影响。
- 用同名目录阻挡西仓文件替换，东仓已更新但清单未变，进程仍采用 12/30。移除测试障碍并重发原版后，新旧读取者都得到 12/30。
- 在第 2 版读完、尚未切换时暂停该线程，让第 3 版先切换，恢复后仍是第 3 版。绕过发布器恢复完整第 1 版时，运行中的进程拒绝回退，**新进程接受了第 1 版**。若要求跨重启防回退，需要目录之外的可信发布记录。

摘要只绑定文件内容，不能证明来源或新鲜度。假设文件大小受控、目录权限可信、发布者串行。未验证多个发布者、跨主机同步、文件监听、容器挂载、断电持久性或实际设备调度。

[PyYAML 整数解析](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py) · [文件替换](https://docs.python.org/3.13/library/os.html#os.replace) · [SHA-256](https://docs.python.org/3/library/hashlib.html) · [线程锁](https://docs.python.org/3.13/library/threading.html#lock-objects) · [只读映射](https://docs.python.org/3.13/library/types.html#types.MappingProxyType) · [返回仓区配额场景](../../docs/scenarios/warehouse-quota-reload.md#yaml-file-release)
