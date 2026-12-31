# PyYAML 阻止重复仓库键覆盖并发配额

## 这个组件在项目中解决什么问题

发货服务从 YAML 读取每个仓库的并发额度。手工加了一行相同的东仓键，普通加载在本实验中保留后一个值，原本的 2 悄悄变成 50。对文件解析本身加入重复键检查，才能在配置映射覆盖之前发现错误。

预期是在配置发布或重载时拒绝整份坏文件，并能指出重复键的行。调用方保留上一份有效额度。两仓文件分开发、一次拣货要读同一版时，见[发布清单和请求快照](#yaml-file-release)。

## 怎么使用

1. 准备 Python 3.9+，在虚拟环境安装 `python -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt`。示例只支持 `warehouses:` 下的字符串仓库键和无前导零的正十进制整数配额。
2. 用 [StrictConfigLoader](quota.py) 继承 `yaml.SafeLoader`，在构建映射时检查每个已解析键是否重复，再装配业务类型。不要用不受限的对象构造 Loader。这个配置子集不支持别名和合并键；若需要覆盖机制，应另行定义并测试优先级。
3. 单份拣货配置先[检查节点类型](#quota-scalar)，再[核对必填仓和设备上限](#single-file-capacity)，再替换活动配置。对 `on` 等在此版本可能被当作布尔值的仓库名，加引号；`true` 不接受为整数额度。生产可在日志里输出文件位置及错误，不把保密配置整份打印出来。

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

<a id="single-file-capacity"></a>
## 一份 YAML 写全了正整数，为什么东仓仍会超量拣货？

[拣货计划](../../docs/scenarios/warehouse-quota-reload.md#single-file-capacity)要求东仓每次最多 12 件，西仓最多 30 件。单看格式，`warehouses: {east: 80, west: 21}` 和只有西仓的文件都能通过 `parse_limits`。业务上一个超量，一个缺仓。

**建议怎么用？** 在单文件重载入口调用 [load_picking_limits](quota.py)，从独立设备清单传入全部仓号和各自上限。不要从新文件推导必填仓或上限。示例假设清单在进程生命周期内固定，只有一个重载执行者。

```python
from pathlib import Path
from quota import load_picking_limits

capacities = {"east": 12, "west": 30}
candidate = load_picking_limits(Path("plan.yaml"), capacities=capacities)
active = candidate
request_plan = active
east_pick = min(40, request_plan["east"])
```

在示例模块目录使用以上代码。文件读取、YAML 解析或业务校验失败时，在重载任务边界记录错误并保留原值，初次启动失败则暂停接单。整份通过后才替换活动引用，每次请求只读一次引用。修正后可重复加载，内容相同不会增加额度。若设备能力已经收紧，先停用不再安全的旧计划，重新核准后再恢复。多个发布者或旧版迟到需另做版本裁决。

### 运行与核对

在仓库根目录使用独立 Python 环境，执行[单文件测试](test_quota.py)和多文件回归。

```sh
python3 -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
python3 -B -O -m unittest discover -s labs/pyyaml-warehouse-quota -v
```

2026-12-24，macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3，真实临时 YAML 文件。两次均为 `Ran 13 tests`、`OK`。在 `test_single_file_rejects_partial_or_oversized_plan_as_a_unit` 中核对两仓各待拣 40 件时的结果。

| 输入 | 结果 |
| --- | --- |
| 冷启动只给西仓 | 抛出异常，未产生计划 |
| 已启用 12/30 后缺仓、多仓、东仓键尾带空格 | 全部拒绝，仍取 12/30 |
| 80/21 或 9/31 | 东仓或西仓超限，另一仓也不切换 |
| 改为 9/21 再重发 | 新请求取 9/21，原请求持有 12/30，直接改原映射失败 |

只验证本机文件和进程内快照，未联调设备、远端配置中心或进程间切换。[官方示例](https://pyyaml.org/wiki/PyYAMLDocumentation) · [解析器](https://raw.githubusercontent.com/yaml/pyyaml/6.0.3/lib/yaml/constructor.py) · [只读映射](https://docs.python.org/3/library/types.html)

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

摘要只绑定文件内容，不能证明来源或新鲜度。假设文件大小受控、目录权限可信、发布者串行。本节未验证多个发布者，另见[同机并发发布](#concurrent-publishers)。未验证跨主机同步、文件监听、容器挂载、断电持久性或实际设备调度。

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

macOS arm64 也可在仓库根运行[临时下载与验证脚本](verify-macos.sh)，需要 Python 3.10+（含 sqlite3）、pip、curl、unzip、shasum 和下载网络。脚本校验 etcd 3.6.8 归档并在临时目录安装 PyYAML，依次验证计划登记、[同机多发布者](#concurrent-publishers)、[按发布号查回执](#publication-receipt)、[按许可回收明细](#receipt-retirement)和[快照恢复](#snapshot-recovery)。退出时只清理本次的临时目录。

```sh
sh labs/pyyaml-warehouse-quota/verify-macos.sh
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
- 保障截至同一 etcd 中的计划登记。未执行真实拣货、扣库存或跨系统派单。若 etcd 与文件一起回退、批准来源不可信或计划键过早删除，不能沿用上述保证。双回档时另见[独立 SQLite 记录与反例](#snapshot-recovery)。大批量任务应另评估存储容量和回收策略。

[etcd 事务与键修订](https://etcd.io/docs/v3.6/learning/api/) · [JSON 网关事务示例](https://etcd.io/docs/v3.6/dev-guide/api_grpc_gateway/) · [一致性保证](https://etcd.io/docs/v3.6/learning/api_guarantees/) · [事务定义](https://github.com/etcd-io/etcd/blob/v3.6.8/api/etcdserverpb/rpc.proto) · [返回仓区配额场景](../../docs/scenarios/warehouse-quota-reload.md#etcd-picking-admission)

<a id="concurrent-publishers"></a>

## 两名发布者都提交第 2 版，拣货应该读哪一份？

**解决什么业务问题？** 两人同时从第 1 版的东仓 12、西仓 30 开始编辑。一份第 2 版改成 18/24，另一份改成 9/21。只用版本号命名目录，两套内容就会争用相同路径。即使拣货端能识别摘要不符，已批准的文件也可能被覆盖，导致无法新增计划。

**建议怎么使用？** 在同一台机器、同一本地文件系统、发布端和读端都遵守约定时，先交付两个互不覆盖的候选目录，再用一个 etcd 批准键选版。文件准备完毕之前仍用旧版。若只有一名串行发布者，可沿用[普通文件清单](#yaml-file-release)。若配置和计划都在 MySQL，先比较[同库版本事务](../mysql-warehouse-quota-revision/README.md)，无需再维护候选目录。

### 交付、切换与登记

1. **开始编辑时**，保存 `db.read(ACTIVE)` 返回的批准键 `mod_revision` 和业务版本。分别作为 `expected_mod` 和 `expected` 提交。只在明确首次初始化时用两个 0。运行中批准键消失要暂停核查，不能从本机备份自动恢复批准权限。
2. **发布端**调用 [deploy](publishers.py)。冻结两仓原始字节，用 [publish 和 Quotas](release.py) 在私有临时目录写整套文件并回读校验。对业务版本和两份具名摘要组成的规范 JSON 计算 SHA-256，作为最终目录名。同一文件系统内用目录改名交付。同名非空目录已存在时只能校验复用，不能覆写或就地修补。
3. **选择生效版本**时，[approve](admission.py) 核对编辑基线与递增版本，再由 etcd 事务比较批准键的修改修订。冲突方保留候选，重新加载并人工处理差异。不要自动换成最新基线重试旧编辑。文件改名和 etcd 写入分两步完成，只有批准键选中的目录可用于新计划。
4. **调度端**统一调用 [plan](publishers.py)。已有尝试先按原需求重放回执。新尝试从批准记录推导目录，核对清单和两份原始字节后，在[登记事务](admission.py)中再次比较同一批准键修订与尝试号不存在。读到旧版后若已切换，旧计划不能写入。未提交的原号可在新批准版下重新计算。

### 最小接入与复现

使用 Python 3.10+、[PyYAML 6.0.3](requirements.txt) 和 etcd 3.6.8。按[上方运行步骤](#etcd-picking-admission)准备独立 Python 环境，把 etcd 放到 PATH 或设置 `ETCD_BIN`。macOS arm64 可直接运行上面的临时下载脚本，同时验证按发布号保存回执的路径。以下示例从仓库根执行，启动器只连接临时回环节点。

```sh
(
  cd labs/pyyaml-warehouse-quota || exit 1
  python3 -B - <<'PY'
from admission import ACTIVE
from publishers import deploy, plan
from verify_etcd import V1, V2, exercise, isolated_etcd

def demo(db, root):
    # 仅在全新临时节点上初始化。V1 和 V2 是两份经确认的测试输入。
    assert db.read(ACTIVE) == (0, None)
    deploy(db, root, 1, V1, expected=0, expected_mod=0)
    mod, active = db.read(ACTIVE)  # 打开编辑页时保存，提交时沿用
    status = deploy(db, root, 2, V2, expected=active["revision"], expected_mod=mod)
    request = {"east": 40, "west": 40}
    receipt, replay = plan(db, root, "batch-17", request)
    assert status == "APPROVED" and not replay
    assert receipt["picked"] == {"east": 9, "west": 21}
    assert plan(db, root, "batch-17", request) == (receipt, True)
    print(status, receipt["revision"], receipt["picked"], "replay=True")

isolated_etcd(lambda endpoint, member: exercise(endpoint, member, run=demo))
PY
)
```

最小示例输出 `APPROVED 2 {'east': 9, 'west': 21} replay=True`。在实际项目中，`db`、`root` 由部署提供，测试夹具 `V1`、`V2` 换成已审阅的两仓字节。保留原任务身份、稳定尝试号和原始需求。回执只证明计划登记过。

从仓库根执行 `python3 -B labs/pyyaml-warehouse-quota/verify_publishers.py`，用[双进程验证脚本](verify_publishers.py)核对以下结果。

```text
PASS two publishers: staged v2 18/24 and 9/21, old=12/30, winner=9/21, late=CONFLICT
PASS replay: unchanged files and approval, original attempt still 12/30, changed demand rejected
PASS killed before approval: staged v3 ignored, new attempt still 9/21
PASS retry: v3 reused, delayed v2 plan absent, same attempt registered 6/15
PASS recreated approval: stale v4 edit rejected despite identical v3 value
PASS damaged v3: no fallback to v2, no new plan, prior receipt unchanged
PASS killed after approval: v4 visible, repeat=REPLAY, recovered attempt=6/15
```

**2026-12-15 实测**，macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8（`4e814e2`）单节点 JSON 网关。两仓各待拣 40 件。测试让两个发布进程都完成文件交付并读完同一基线，再按指定顺序放行事务。9/21 先获批，18/24 迟到被拒。两个进程都准备好时，新增计划仍按 12/30 登记。切换后新计划读 9/21，旧尝试重放仍为 12/30。

| 故障点 | 核对结果与恢复 |
| --- | --- |
| 候选已就位，在请求批准前强停发布进程 | 第 3 版目录存在，第 2 版继续服务。重交第 3 版复用原目录。恰在切换前读完第 2 版的计划登记失败，原号重试得到 6/15。 |
| 删除后按相同内容重建批准键 | 业务版本仍为 3，键修订已变化。旧编辑尝试发布第 4 版被拒绝。重建仅用于故障注入。 |
| 故意损坏当前西仓文件 | 保留第 2 版也不回退，不新增计划。原回执仍可读。原版重交不会修补坏目录。复核原始输入后，另发业务第 4 版的 6/15。 |
| etcd 已应答，发布进程向调用方返回前被强停 | 重新读取批准键确认第 4 版，原内容再交返回 `REPLAY`，修改修订不变，先前未登记的尝试按 6/15 成功。 |

只在当前批准内容完全相同时把重交视为重放。并发提交相同内容仍可能先收到冲突，先核对现行批准记录。若已有更新版本，单凭当前值无法断言先前操作是否曾生效。若要区分哪次请求成功，见[按发布请求号保留批准回执](#publication-receipt)。

本例假定同一用户可读写受信目录，所有发布者只追加已校验目录，所有新计划通过同一批准键准入。落选候选和历史目录会占空间，不按最新文件时间选版或自动清除。未测跨主机挂载、目录回收、断电持久性、etcd 集群故障、etcd 与文件同时回退、外部设备派单或库存扣减。

[etcd 事务语义](https://etcd.io/docs/v3.6/learning/api/#transaction) · [JSON 网关](https://etcd.io/docs/v3.6/dev-guide/api_grpc_gateway/) · [官方条件事务示例](https://github.com/etcd-io/etcd/blob/v3.6.8/tests/integration/clientv3/examples/example_kv_test.go) · [Python 目录改名](https://docs.python.org/3.13/library/os.html#os.rename) · [场景与选型](../../docs/scenarios/warehouse-quota-reload.md#concurrent-publishers)

<a id="publication-receipt"></a>

## 第 2 版发布超时，第 3 版已经生效，怎样核实第 2 版有没有成功？

**解决什么业务问题？** 运营把两仓每批限额从 12/30 调为 9/21，没等到回复。另一位管理员后来调为 6/15。查询当前值不能判断第一次编辑是否获批，直接重发也可能误把同事的修改改回去。

**建议怎么使用？** 只关心当前配置时，用[按内容发布](#concurrent-publishers)即可。需要追查每次获批操作、且有独立 etcd 和可信共享目录时，为每次编辑单独分配发布号，同一事务写入生效内容和成功回执。该方式多保留一个键，需要控制写权限与保留期。示例限同机、一个拣货线、少量配置更新。

### 接入与恢复

1. **打开编辑页**时保存业务版本 `expected` 和批准键的 `mod_revision` 即 `expected_mod`。提交前保存不可复用的发布号、目标版本和两仓文件原始字节。文件按仓分别算摘要，即使只改了空白也视为不同输入。绑定的是请求，操作员身份仍需上层鉴权。
2. **发布接口**调用 [receipts.publish](receipts.py)。再次收到已成功的请求时，只有原基线、目标版和两仓摘要完全相同才回原修订。新请求必须基于现行批准、业务版本递增，并通过[两仓文件校验](release.py)与[目录交付](publishers.py)。落盘只表示候选已就位。
3. **生效点**在 [Gateway.put_many_if](admission.py)。用 `/v3/kv/txn` 比较批准键修改修订没有变化且 `publications/<发布号>` 不存在，再同时写批准键和回执键。两键具有同一提交修订。两人提交相同版本和文件，只有获批的发布号有记录。若同号并发，条件失败方再读该号，精确匹配才当重放。
4. **超时或重启**先调用只读的 `lookup(db, request)`。返回原提交修订和请求内容时，核对原始编辑数据。这里的修订是 etcd 写入序号，业务版本另从 `receipt["approved"]["revision"]` 读取。启用[明细回收](#receipt-retirement)后，`Retired` 表示号码已保留但编辑内容不再可查。返回 `(0, None)` 只表示查询时没看到成功回执，原事务仍可能在途。仍允许生效时才用原号原参重试，收到 `Conflict` 先查清差异。服务不可达时不要推断失败。现行批准缺失时停止新发布，历史回执不能授权自动恢复。
5. **调度**继续按拣货尝试号调用 [plan](publishers.py)。查到早先的成功回执不会切换现行批准，也不会重新派发已登记的计划。

### 最小运行与结果核对

Python 3.10+、[PyYAML 6.0.3](requirements.txt)、etcd 3.6.8。保持断言开启，设置 `ETCD_BIN` 指向本机可执行文件或将其放入 PATH。下列两段都从仓库根运行，各自启动独立回环单节点和临时数据目录。macOS arm64 也可直接执行[上方临时下载及验证脚本](#etcd-picking-admission)，其中包含完整故障用例。

```sh
(
  cd labs/pyyaml-warehouse-quota || exit 1
  python3 -B - <<'PY'
from admission import ACTIVE
from publishers import deploy
from receipts import lookup, publish
from verify_etcd import V1, V2, exercise, isolated_etcd

def demo(db, root):
    # 仅在一次性空节点初始化。正式更新从已批准的第 1 版开始。
    assert db.read(ACTIVE) == (0, None)
    deploy(db, root, 1, V1, expected=0, expected_mod=0)
    mod, active = db.read(ACTIVE)
    edit = dict(expected=active["revision"], expected_mod=mod)
    commit, replay = publish(db, root, "quota-east-02", 2, V2, **edit)
    saved, receipt = lookup(db, "quota-east-02")
    assert not replay and saved == commit
    assert (saved, receipt["approved"]) == db.read(ACTIVE)
    assert publish(db, root, "quota-east-02", 2, V2, **edit) == (commit, True)
    print("approved", receipt["approved"]["revision"], "same receipt on retry")

isolated_etcd(lambda endpoint, member: exercise(endpoint, member, run=demo))
PY
)
```

最小调用输出 `approved 2 same receipt on retry`。继续运行[故障与并发用例](verify_receipts.py)，核对退出码为 0 及以下结果。

```sh
python3 -B labs/pyyaml-warehouse-quota/verify_receipts.py
```

```text
PASS unread v2 response: approval and receipt at same revision, batch-a=9/21
PASS identical v2: content-only REPLAY, different publication id has no receipt
PASS compacted v2 history: original receipt replayed, changed edit rejected
PASS active v3 unchanged: batch-a replay=9/21, new batch-b=6/15
PASS concurrent edits: same id same bytes replay; distinct ids or changed bytes one winner only
PASS missing active key: historical receipt readable, no new approval or receipt
```

**2026-12-16 实测**，macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8（`4e814e2`）。每仓需求 40 件。[原例程](https://github.com/mengxiangsama/middleware-component-lab/blob/76aef1fdbe47aff5f55f6b3f81c0586cb2ff80ed/labs/pyyaml-warehouse-quota/admission.py)在内容相同的第二次提交时返回 `REPLAY`，换版后重交曾经成功的内容却会冲突。它只能判断当前内容。

- [未读回复用例](verify_etcd.py)把真实事务送至网关，用独立连接观察提交后关闭发送连接，未读取响应。先读到第 2 版历史，再按第 3 版的修订执行压缩，确认旧修订查询明确返回已压缩。原发布回执仍是单独保留的当前键值，重试前后批准键的值与修订都未变。
- 两个线程交付目录后同步竞争。同号同内容一次提交、一次重放。不同号同内容或同号不同内容均仅一方获批。另核对缺仓不留成功记录、同号改基线或目标版被拒、删除批准键后不自动初始化。
- 只保留成功回执，不记录所有尝试。旧版发布未写回执时不能追溯补证。回执键不设租约，在需要追查或可能重试期间不得清除或复用。历史压缩只移除旧修订。整库回档可能连新写入的回执一起丢失，需要备份之外的独立证据。这组测试不含[按许可回收回执明细](#receipt-retirement)，也未验证持续审计存档、集群切换、etcd 和文件一同回退、跨机共享盘或实际设备执行。

[etcd 事务与修订](https://etcd.io/docs/v3.6/learning/api/#transaction) · [历史压缩](https://etcd.io/docs/v3.6/op-guide/maintenance/) · [官方事务与压缩示例](https://github.com/etcd-io/etcd/blob/v3.6.8/tests/integration/clientv3/examples/example_kv_test.go) · [场景选择](../../docs/scenarios/warehouse-quota-reload.md#publication-receipt)

<a id="receipt-retirement"></a>

## 两仓配额已经换版，旧发布回执可以删吗？

**解决什么业务问题？** 第 2 版发布号 `tighten` 已经用过，第 3 版正在生效。如果删掉 `publications/tighten`，迟到的客户端以第 3 版为基线再次使用这个号，可能把第 4 版发布成功。以后再查同一个号就会得到另一份审批。

**建议怎么使用？** 只要仍需按原参数重试、对账或举证，就[保留完整回执](#publication-receipt)。若这些要求均已结束，又要禁止旧号复用，先由可信业务方逐笔许可，再把旧值替换成仅保存原回执修订和许可修订的标记。原键不删除、不设过期。标记可以阻止重用，不能重建两仓文件摘要或核对当年的编辑内容。

### 接入位置和恢复

1. **先升级读写方。** [`lookup` 和 `publish`](receipts.py) 都区分三种情况。完整回执按原请求核对。查不到键时仍不能推断发布失败。遇到标记时抛出 `Retired`，停止自动重试，提示明细已回收。不要拿标记自身的修改修订冒充原发布结果。确需一次新编辑时重新读取现行批准并申请新号。
2. **在业务确认结束后签发许可。** 从原回执读出 etcd 的 `mod_revision` 作为 `receipt_mod`。签发方调用 [`authorize(db, request, receipt_mod)`](retention.py)，保存它返回的 `permit_mod`。该操作检查原回执未改变，现行批准的业务版本和修订均更新。发布了新版不自动触发回收。演示用显式调用代表人工决定，未实现审批系统或保留期计算。
3. **需要暂停时**，用 `revoke(db, request, permit_mod)` 在许可键留下撤销记录。重新批准时须把返回的撤销修订作为 `revoked_mod` 传给 `authorize`。旧任务不能自行换成新许可。若回收先提交，撤销会失败，无法凭标记恢复明细。
4. **回收任务**固定携带发布号、原回执修订和本次许可修订，调用 `retire(db, request, receipt_mod, permit_mod)`。[etcd 条件事务](admission.py)同时比较现行批准、原回执和许可的修改修订，原位写标记并删除这一张许可。若发生换版、许可变化或批准缺失，保留证据并重新核查。不要对回执前缀做范围删除。
5. **响应丢失时**，回收任务以相同三项输入复核。首个提交返回 `RETIRED`，匹配原标记时返回 `REPLAY`，不会再改键。这里的重放仅指回收操作。拣货方仍按[原尝试号查计划](publishers.py)，不重发任务、不删除候选目录。

### 运行与结果核对

使用 Python 3.10+、[PyYAML 6.0.3](requirements.txt) 和 etcd 3.6.8。把本机 `etcd` 可执行文件放入 PATH 或设置 `ETCD_BIN`。从仓库根执行下列命令。macOS arm64 也可以直接运行[临时安装与回归脚本](#etcd-picking-admission)。

```sh
python3 -B labs/pyyaml-warehouse-quota/verify_retention.py
```

[完整断言](verify_retention.py)通过[回环启动器](../etcd-packing-route-mod-revision/verify.py)顺序启动两个独立临时节点。第一个节点故意直接删除旧回执，第二个节点验证按许可回收。2026-12-16，macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8（`4e814e2`）实测。关键输出如下。

```text
PASS unsafe deletion: same publication id accepted again, v2 -> v4
PASS active v2 protected; v3 alone cannot retire v2, exact edit still replayable
PASS permit revoked and reissued: stale grant, retire and revoke rejected
PASS unread retirement reply: value bytes 249->31, permit absent, stable replay
PASS compacted: retired ID blocks original and v4 edits; v3 unchanged, old=9/21 new=6/15
PASS cutover before retirement: stale transaction left receipt and permit intact
PASS two collectors: one RETIRED, one REPLAY, permit consumed
PASS delayed publisher readback: Retired, not a new approval revision
PASS missing approval: retained full receipt and permit
```

- 换版后没许可，原编辑仍能重放。读完旧许可后撤销并以相同内容重新签发，迟到的回收不能用掉新许可。两个回收者在写入前会合，最终只有一次改变状态。
- [丢回复用例](verify_etcd.py)不读取事务回复，由另一连接观察原键修订确实改变。重试后标记未变。旧版审批回执的当前值由 249 缩至 31 字节，这是本次输入的值长度。每个编号仍占一个键，未测磁盘释放量。
- [历史查询与压缩](verify_receipts.py)先确认原修订还能读出完整内容，压缩后该历史查询才失效。当前标记仍挡住原参数重发及同号改发第 4 版。旧批次保持东仓 9、西仓 21，新批次按第 3 版登记 6/15。
- 模拟发布已提交但回读太晚，期间经历换版和明细回收，原调用得到 `Retired`。仍需向调用方证明结果的业务应延长保留。未验全库回档、跨机切换、实际审批授权、独立审计归档或设备派单。

[etcd 事务](https://etcd.io/docs/v3.6/learning/api/#transaction) · [3.6.8 请求定义](https://github.com/etcd-io/etcd/blob/v3.6.8/api/etcdserverpb/rpc.proto) · [历史压缩与空间整理](https://etcd.io/docs/v3.6/op-guide/maintenance/) · [返回仓区配额场景](../../docs/scenarios/warehouse-quota-reload.md#receipt-retirement)

<a id="snapshot-recovery"></a>
## etcd 和配额文件都恢复到旧版，会多拣或重复安排吗？

**解决什么业务问题？** 东、西仓各待拣 40 件。备份时批准上限为 12/30，后来收紧至 9/21。把 etcd 和配置目录都还原到备份时，两边会互相印证旧额度。快照之后的计划也可能消失。只补回最新版文件，仍可能把办过的批次再登记一次。

**建议怎么使用？** 调度量小、入口集中在一台机器，且有一个不会随上述两份数据回退的持久目录时，可在事故前用 SQLite 保存独立批准依据和每个尝试号的拟登记内容。账目不齐就暂停核对。只有文件会回退时，用[独立 etcd 批准](#etcd-picking-admission)更简单。若已有同库业务事务，先看[MySQL 版本方案](../mysql-warehouse-quota-revision/README.md)，该方案的事务测试也不能证明整库回档后仍能防重。

### 接入位置与代价

1. **上线前**，在空白拣货线调用 [initialize(journal, revision, files)](recovery.py)。`journal` 是专属 SQLite 文件路径，不能随 etcd 或 YAML 还原。`files` 来自独立核准的东、西仓原始字节。已有存量任务时先核清历史再切换，不能直接建空表补救。所有入口都必须使用同一本账。
2. **收紧配额时**，先用 `advance` 保存可信业务版本和两仓摘要，再用 [deploy](publishers.py) 交付对应候选并条件切换 etcd。版本降低或同版换内容会拒绝。两步之间新计划暂停。若发布失败，先核对原请求，再完成原交付或批准更高版本，不能用回档内容覆盖 SQLite。
3. **调度入口**调用 `guarded_plan(db, root, journal, attempt, outstanding)`。`db` 是 [Gateway](admission.py)，`root` 是按内容存放的发布目录，尝试号与原始待拣量由业务持久化。新号先核对 SQLite、etcd 及两份 YAML，计算计划并在 SQLite 提交占号记录，然后才向 etcd 发请求。普通读写按 `mode=rw` 打开，文件丢失不能自动初始化。
4. **写入时**，再用 `BEGIN IMMEDIATE` 锁住本机写入并复核批准。etcd 同一事务检查批准键的修改修订、批准值原始字节和计划键不存在。示例的网关使用相同的排序 JSON 编码比较和写入。另一个发布者若换了版，旧计划无法写入。因有本机写锁跨越网关调用，应限制等待时间，锁忙或服务失联时暂停新增。
5. **恢复前**，隔离原集群、旧发布者及在途写入。恢复后保持独立账不动，核对可信版本与两仓文件，确认旧请求的处理状态，再按下表决定是否接单。不要只靠 `mod_revision` 跨恢复辨认版本，也不要让旧工作进程直接重连新集群。

| 原尝试的状态 | 处理方式 |
| --- | --- |
| SQLite 与 etcd 均无记录，且三处批准内容一致 | 新尝试可登记。只在 SQLite 历史完整时适用 |
| 本地记录和 etcd 计划完全一致，原始需求未变 | 只返回原计划及 `replayed=True`。同号改量拒绝 |
| 本机已占号，etcd 查不到，或两边记录有差异 | 保留原号，核对任务、派单与设备记录。即使实际在发送前退出，也不得自动改号重做 |
| 只有 etcd 有计划或本地文件缺失 | 先核实是否漏迁历史或错误恢复。不能自动补写空账 |

这里明确接受“少登记，待核查”的代价。两个数据库没有共同事务。尝试号一经占用，即使后续条件写失败也不自动释放。回执只说明登记，不能证明设备执行。保留全部尝试会占用空间，未实现人工裁决、清理或派单。

### 用一次真实快照复现

macOS arm64，准备 Python 3.10+（含 sqlite3）、pip、curl、unzip、shasum 和下载网络。在仓库根执行[整组验证](verify-macos.sh)，退出码应为 0。

```sh
sh labs/pyyaml-warehouse-quota/verify-macos.sh
```

若已在独立环境安装 [PyYAML](requirements.txt)，且同一目录有 3.6.8 的 `etcd`、`etcdctl`、`etcdutl`，设置 `ETCD_BIN` 为其中 etcd 的绝对路径，可单独运行 `python3 -B labs/pyyaml-warehouse-quota/verify_recovery.py`。

2026-12-16，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、PyYAML 6.0.3、etcd 3.6.8（`4e814e2`）。[断言](verify_recovery.py)在 12/30 时执行 `etcdctl snapshot save`，再批准 9/21 并登记第二批。原节点退出后，[启动器](../etcd-packing-route-mod-revision/verify.py)依次用 `etcdutl snapshot restore` 恢复到三个全新目录，每次仅有一个回环节点。下列斜线左右依次为东、西仓件数。

```text
PASS snapshot at 12/30; independent approval and late plan advanced to 9/21
PASS restored v2=18/24 reuses mod_revision; MOD alone admits 9/21, VALUE blocks
PASS double rollback: unguarded 12/30, guarded fresh absent, early receipt replay only
PASS restore approved files: fresh 9/21 once, missing late receipt still on hold
PASS unread reply replays; pre-send exit holds attempt; missing SQLite never initialized
PASS two workers: one reservation, one creation, retry returns the recorded plan
PASS changed approval before write: old attempt held, independent new batch 6/15
PASS negative control: rolling SQLite back too allows late again at 12/30
```

- 第一次恢复后发布内容不同的第 2 版 18/24，批准键修订恰好与原第 2 版相同。重放预先保存的事务请求时，完整比较拒绝写入。去掉值比较的对照错误写入了 9/21。实验没有提升恢复修订，复用修订号只是一种可能。
- 第二次恢复保留独立账。旧流程仍可登记 42 件，新流程暂停。恢复批准版后新批次登记 30 件，快照前的原号只重放，快照后丢失回执的原号仍被拦住。另测两个 Worker 竞争、子进程发送前退出、已提交但连接未读响应和临写前换版。
- 第三次把 SQLite 也还原，旧号被当作新号再次登记了 42 件。**三份记录都回退时，此方案失效。** 本次只在同机选择性还原，未测试独立存储介质故障、断电、多机接管、并行集群或真实派单。只有旧备份，不能据此还原快照之后的发布回执。

[etcd 恢复与修订提升](https://etcd.io/docs/v3.6/op-guide/recovery/) · [事务比较](https://etcd.io/docs/v3.6/learning/api/) · [SQLite 写事务](https://sqlite.org/lang_transaction.html) · [SQLite 打开模式](https://sqlite.org/uri.html) · [回到场景](../../docs/scenarios/warehouse-quota-reload.md#snapshot-recovery)

<a id="quota-scalar"></a>

## 为什么设备上限正确，东仓仍从 2 件意外变成 12 件？

[仓区配额热更新](../../docs/scenarios/warehouse-quota-reload.md#quota-scalar)要求单一仓库名和整数额度。以下两份输入在旧实现中均得到东仓 12、西仓 1，其他字段被忽略。逐份作为独立文件读取。

```yaml
warehouses: {east: !!int {=: 12, other: 2}, west: 1}
```

```yaml
warehouses: {!!str {=: east, other: west}: 12, west: 1}
```

[StrictConfigLoader](quota.py) 在构造标量前要求 ScalarNode。允许配置所需的显式字符串和十进制整数标签，拒绝映射冒充单值，包括重复等号。调用方捕获 yaml.YAMLError、ValueError 和文件读取错误，停止本次切换，不在异常分支写默认值。修正为 `warehouses: {east: 9, west: 1}` 后重新加载。

从仓库根目录在独立虚拟环境运行[文件测试](test_quota.py)和发布回归。

```sh
python3 -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、PyYAML 6.0.3。旧版 13 项通过但误收上述文件。修复后两轮各 14 项通过，覆盖三种错误结构、修正重交、重复键、容量上限、迟到版本与请求快照。没有运行 etcd 或真实仓库设备。

```text
tagged mappings rejected=3; retained=2/1; corrected=9/1
```

[节点示例](https://pyyaml.org/wiki/PyYAMLDocumentation) · [6.0.3 标量构造](https://raw.githubusercontent.com/yaml/pyyaml/6.0.3/lib/yaml/constructor.py) · [节点组成](https://raw.githubusercontent.com/yaml/pyyaml/6.0.3/lib/yaml/composer.py)

<a id="tag-reload"></a>
## 错误标签导致配额重载中断，如何继续接收修正？

**解决什么业务问题？** 原解析器读取东仓配额时，分别把 `!!bool 9`、`!!timestamp bad`、`!!float ""` 交给 PyYAML 6.0.3 内置构造器，实测抛出 KeyError、AttributeError、IndexError。只捕获预期配置错误的循环会中断。即使文件摘要匹配也有这个问题。

**建议怎么使用？** 仅处理本例仓库配置时，用 [StrictConfigLoader](quota.py) 限定映射、字符串和十进制整数。布尔值先校验拼写，再由业务校验拒绝布尔仓名或额度。时间、浮点等无关类型直接拒绝。只修改专用加载器。其他业务若需要日期或浮点数，应按各自格式校验。

在每次文件通知或定期复查时调用 [Quotas.reload](release.py)。在单次调用边界捕获 yaml.YAMLError、ValueError 和 OSError，记录文件位置和错误类别，保留旧快照并继续等待下一轮。首次加载失败则暂停拣货。若任务已经退出，先恢复重载任务。修正时由可信发布者重新交付整包和清单，同版同内容重复加载复用快照。处理中请求继续用入场时取得的对象。

独立 Python 环境中从仓库根运行[文件回归](test_release.py)。

~~~sh
python3 -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
python3 -B -O -m unittest discover -s labs/pyyaml-warehouse-quota -v
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3，两次各 15 项通过。核对输出中的两行。

~~~text
tags: rejected=6 retained=12/30 cold=blocked
repaired v2=18/24 replay=same in-flight=12/30
~~~

三种标签分别写入发布版本和东仓文件，六次均触发 yaml.YAMLError。新旧实例在修正后均能加载 v2。实测本地文件和快照，未测守护进程拉起、设备联动或 etcd。参考 [PyYAML 构造器](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py)和[加载器文档](https://pyyaml.org/wiki/PyYAMLDocumentation)。
