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
- 在第 2 版读完、尚未切换时暂停该线程，让第 3 版先切换，恢复后仍是第 3 版。绕过发布器恢复完整第 1 版时，运行中的进程拒绝回退，**新进程接受了第 1 版**。若要求跨重启防回退，见[独立 etcd 批准记录与条件登记](#etcd-picking-admission)。

摘要只绑定文件内容，不能证明来源或新鲜度。假设文件大小受控、目录权限可信、发布者串行。未验证多个发布者、跨主机同步、文件监听、容器挂载、断电持久性或实际设备调度。

[PyYAML 整数解析](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py) · [文件替换](https://docs.python.org/3.13/library/os.html#os.replace) · [SHA-256](https://docs.python.org/3/library/hashlib.html) · [线程锁](https://docs.python.org/3.13/library/threading.html#lock-objects) · [只读映射](https://docs.python.org/3.13/library/types.html#types.MappingProxyType) · [返回仓区配额场景](../../docs/scenarios/warehouse-quota-reload.md#yaml-file-release)

<a id="etcd-picking-admission"></a>

## 旧备份恢复后，怎样阻止新进程按过大的配额登记拣货？

**解决什么业务问题？** 东、西仓各待拣 40 件，配额已从 12/30 收紧到 9/21。旧目录连同清单一起恢复后，摘要仍自洽。仅检查本地文件会按 42 件做计划，比当前批准的 30 件多 12 件。即便启动时检查过版本，登记之前审批也可能发生变化。

**建议怎么使用？** 已有独立于配置目录的 etcd，计划数量较小，且允许在无法核实授权时停止新增计划，可把生效依据和尝试回执放在同一集群。文件负责交付，etcd 决定是否允许创建计划。若只需进程内一致性，用[文件快照](#yaml-file-release)即可。若计划和配额原本都在一个 MySQL 中，优先在同库设计事务，参考[配额版本](../mysql-warehouse-quota-revision/README.md)。

### 接入位置与顺序

1. **发布端**从已批准的两份原始字节生成版本与摘要，用 [approve](admission.py) 写 `/lab/picking/line-a/approval`。首次登记显式传 `expected=0`，之后传编辑时看到的业务版本。禁止从恢复出来的目录自动重建批准记录。相同版本相同内容直接重放，改内容须升版。文件交付复用 [publish](release.py)，两个系统的切换不是一次提交，切换期间不匹配就暂停新增。
2. **调度入口**从持久化任务取得稳定的尝试号和原始待拣量。调用 `register(db, root, "batch-17", {"east": 40, "west": 40})`。本例中 `db` 是连接临时节点的 `Gateway(port)`，`root` 是两仓 YAML 目录。先按尝试号查原计划。已提交时核对原始需求，返回原结果和 `replayed=True`，不再次派单。同号改量即使计算后的件数相同也报冲突。
3. **新计划**从同一份完整快照计算两仓各自的 `min(待拣量, 上限)`。业务版本与两份摘要必须分别匹配独立批准记录。保存批准键的 `mod_revision`，不要用响应头的全局修订号。登记时通过一个 `/v3/kv/txn` 同时比较批准键的修改修订未变、`plans/<尝试号>` 的 `version=0`，都成立才写计划。这样即使批准键被删后以同样内容重建，旧写入也会失败。
4. **恢复**时区分三种结果。事务比较失败先查同号计划，有记录就核对后重放。查不到则暂停，核实批准版并重新交付匹配文件后再用原号重算。超时或未收到响应时结果未知，恢复连接后先查原号。已有回执只证明当时登记过，审批收紧后若需取消已登记计划，应走独立业务流程。

例程固定一个合成作业范围，`line-a` 下的计划键不加租约、不主动删除。接入时要隔离环境、租户、作业线及尝试号，并将原单身份与需求一起绑定。键的保留期须覆盖重试和对账期。只让可信发布者修改批准记录。演示节点仅限回环，无生产权限隔离。

### 运行与核对

在仓库根目录的独立 Python 环境运行。已安装 [etcd 3.6.8](https://github.com/etcd-io/etcd/releases/tag/v3.6.8) 时，将可执行文件放在 PATH 中或设置 `ETCD_BIN`，无需预先启动服务。

```sh
python3 -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt
python3 -B labs/pyyaml-warehouse-quota/verify_etcd.py
```

macOS arm64 也可安装上述 Python 依赖后，用下面这段命令替代第二行。它只在临时目录下载和解包，退出时清理。

```sh
(
  set -eu
  work=$(mktemp -d "${TMPDIR:-/tmp}/etcd-quota.XXXXXXXX")
  trap 'rm -rf -- "$work"' EXIT
  curl -q -fsSL --proto '=https' --max-time 90 \
    https://github.com/etcd-io/etcd/releases/download/v3.6.8/etcd-v3.6.8-darwin-arm64.zip \
    -o "$work/etcd.zip"
  (cd "$work" && printf '%s  %s\n' \
    fa4e24e95c813d63123b19e939fa007251d16a9147bb20dee7cfafe770fc04a8 etcd.zip | shasum -a 256 -c -)
  unzip -p "$work/etcd.zip" etcd-v3.6.8-darwin-arm64/etcd > "$work/etcd"
  chmod 700 "$work/etcd"
  ETCD_BIN="$work/etcd" python3 -B labs/pyyaml-warehouse-quota/verify_etcd.py
)
```

2026-12-15，macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8（`4e814e2`）。[验证脚本](verify_etcd.py)复用[隔离启动器](../etcd-packing-route-mod-revision/verify.py)，仅在随机回环端口启动独立单节点。通过真实 JSON 网关读取和写入，逐笔核对计划键、原始需求、配额版本、件数和重放标记。正常完成时应看到以下输出。

```text
PASS cutover: approved v2 between validation and write, delayed v1 plan absent
PASS retry: uncommitted attempt recalculated under v2, registered=9/21
PASS restart: files alone=12/30, approved=9/21, stale plan absent
PASS unread reply: original v1 receipt unchanged after cutover, changed demand rejected
PASS approval: missing, same revision different bytes, unapproved higher revision blocked
PASS race: two workers, created=1 replayed=1, registered=9/21
PASS recreate: same approved content, new mod_revision, old write rejected
PASS recovery: unreachable endpoint stopped work, original attempt registered 9/21 after recovery
```

- 用线程事件在写事务前暂停，分别切换批准版和重建批准键。用屏障让两个 Worker 对同号同时提交。另起 Python 进程读取实际还原的旧文件。
- 未读回复用例在旁路连接观察到提交后，发送方主动关闭连接。失联用例连接一个已绑定但不监听的回环端口，核对计划不存在，再换回真实节点用原号登记。未测试集群分区或选主。
- 保障截至同一 etcd 中的计划登记。未执行真实拣货、扣库存或跨系统派单。若 etcd 与文件一起回退、批准来源不可信或计划键过早删除，不能沿用上述保证。大批量任务应另评估存储容量和回收策略。

[etcd 事务与键修订](https://etcd.io/docs/v3.6/learning/api/) · [JSON 网关事务示例](https://etcd.io/docs/v3.6/dev-guide/api_grpc_gateway/) · [一致性保证](https://etcd.io/docs/v3.6/learning/api_guarantees/) · [事务定义](https://github.com/etcd-io/etcd/blob/v3.6.8/api/etcdserverpb/rpc.proto) · [返回仓区配额场景](../../docs/scenarios/warehouse-quota-reload.md#etcd-picking-admission)
