# Mosquitto MQTT 5 遗嘱检测仓库终端意外掉线

仓库终端断电或网络断开时，设备可能来不及上报离线状态。终端可以在连接时预先登记 MQTT 遗嘱。Mosquitto 检测到连接意外关闭后，代终端向状态主题发布遗嘱，监控服务收到后更新终端在线状态。计划维护的终端正常发送 `DISCONNECT`，broker 会取消该连接的遗嘱。

| 组件 | 在项目里的用法 |
| --- | --- |
| 仓库终端与 Paho MQTT 客户端 | 在 MQTT 5 `CONNECT` 之前配置遗嘱消息，上线后向设备自己的状态主题发布在线消息。 |
| Mosquitto | 处理终端连接关闭，并依据遗嘱延迟、会话期限和断开原因决定何时发布遗嘱。 |
| 监控服务 | 订阅 `warehouse/terminals/+/status`，用带终端 ID 的主题更新各设备的状态。 |

## 接入步骤

1. 为每个终端分配独立的 Client ID 和状态主题，比如 `warehouse/terminals/terminal-network-loss/status`。
2. 在 Paho `connect()` 前调用 `will_set()`，将 `offline-unexpected` 作为 QoS 1 遗嘱。示例设置 MQTT 5 `WillDelayInterval=1` 秒、`SessionExpiryInterval=60` 秒。broker 检测到异常断开后，达到遗嘱延迟或会话结束时会处理遗嘱，以先发生的条件为准。
3. 监控服务先订阅状态主题，再处理终端发出的 `online` 和 broker 发出的 `offline-unexpected`。QoS 1 允许重复投递，监控服务应按终端 ID 和连接代次处理重复与迟到消息。本例只验单次连接。
4. 计划下线时，终端可以先上报维护状态，再发送正常的 MQTT `DISCONNECT`。检测真实网络异常的时间也受网络和 Keep Alive 影响。

## 运行与验证

需要 Python 3 和支持 MQTT 5 的 Mosquitto。实验使用 macOS ARM64 上从官方发行源码构建的 Mosquitto 2.1.4 和 Paho MQTT 2.1.0。可按官方安装页安装 Mosquitto，并用 `mosquitto -h` 核对版本。[Mosquitto 下载与安装](https://mosquitto.org/download/)

从仓库根目录运行以下命令。验证脚本创建独立的 broker 进程和临时配置，监听本机回环接口上的临时端口。

```sh
(
  set -eu
  venv_dir=$(mktemp -d)
  trap 'find "$venv_dir" -depth -delete' EXIT
  python3 -m venv "$venv_dir"
  "$venv_dir/bin/python" -m pip install --no-cache-dir -r labs/mosquitto-warehouse-last-will/requirements.txt
  "$venv_dir/bin/python" labs/mosquitto-warehouse-last-will/verify.py "$(command -v mosquitto)"
)
```

测试先观察两个终端各自的在线消息。维护终端发送正常 `DISCONNECT`，并由 broker 日志确认。另一终端关闭 TCP 连接，监控订阅收到它的 QoS 1 遗嘱。监控端随后确认验证标记，并核对整个观察序列里没有维护终端的遗嘱。

```text
terminal-maintenance: online, then normal DISCONNECT accepted by broker
terminal-network-loss: socket closed, monitor received offline-unexpected at QoS 1
Monitor received the verification marker with no maintenance-terminal Will
```

## 官方资料

- [MQTT 5.0 规范及遗嘱属性](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html)
- [Eclipse Mosquitto 配置手册](https://mosquitto.org/man/mosquitto-conf-5.html)
- [Paho MQTT 客户端 Will API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html#paho.mqtt.client.Client.will_set)

<a id="late-monitor"></a>
## 断线时收到了遗嘱，新监控为什么还读到在线？

[仓库终端离线监控](../../docs/scenarios/terminal-disconnect-status.md)需要让新订阅者看到最后状态。只保留上线消息会留下错误快照。让遗嘱也在同一主题使用 `retain=True`。正常停机则先发布保留的维护状态，等 PUBACK 后再断开。

使用上面的环境，在退出虚拟环境子 Shell 前追加下面一行，或在已安装依赖的环境从仓库根目录运行场景页的命令。

```sh
"$venv_dir/bin/python" labs/mosquitto-warehouse-last-will/snapshot.py "$(command -v mosquitto)"
```

[对照脚本](snapshot.py)复用[本机 broker 和连接管理](verify.py)，三组使用不同主题，均保留上线状态。先确认实时订阅收到遗嘱或服务端记录了正常断开，再以新 Client ID 清洁启动并订阅。核对主题、内容、QoS 1 和保留标记。输出的 retain 指新订阅收到的快照。

2026-12-24 在 macOS 26.5 arm64、CPython 3.13.7、Paho MQTT 2.1.0、[Mosquitto 2.0.22 源码](https://mosquitto.org/files/source/mosquitto-2.0.22.tar.gz)构建的本地单节点实测两次，均输出以下三行。

```text
unretained-will live=offline-unexpected late=online retain=1
retained-will live=offline-unexpected late=offline-unexpected retain=1
planned-stop live=maintenance late=maintenance retain=1
```

第一行是错误配置对照。实时监控已经收到离线，旧的保留值却仍是在线。第二行验证遗嘱替换快照，第三行验证正常下线的维护快照。原脚本也复跑通过。测试主动关闭 TCP，不测网络黑洞、重连竞争、broker 重启或实际硬件。

[服务端](https://github.com/eclipse-mosquitto/mosquitto/releases/tag/v2.0.22) · [保留消息](https://mosquitto.org/man/mqtt-7.html) · [遗嘱接口](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) · [客户端示例](https://raw.githubusercontent.com/eclipse-paho/paho.mqtt.python/v2.1.0/examples/client_sub.py)

<a id="overlap"></a>

## 新连接仍在线，为什么旧连接的遗嘱会让大屏报离线？

**推荐按连接代次隔离保留消息。** 两个进程交接同一把扫码枪时，旧 TCP 连接可能在新连接上线后才断。共享主题只保留最后一次写入，迟到的旧遗嘱会覆盖新上线。若终端只能使用固定主题，先保证旧连接及其遗嘱已处理完再切换，或由权威服务核实后生成独立快照。[场景与取舍](../../docs/scenarios/terminal-disconnect-status.md#overlap)

1. 连接管理端分配不复用的代次及不同 Client ID。终端用 [terminal](verify.py) 在连接前向 `warehouse/terminals/<id>/<代次>/status` 登记保留遗嘱，连接后在同一主题发布保留的 online。示例用 MQTT 5、QoS 1、遗嘱延迟 1 秒、会话期限 60 秒。
2. 监控从权威记录读取当前代次，按 [overlap](snapshot.py) 只读当前主题。通配订阅仅作实验观察。实际切换时按代次过滤旧订阅中排队的回调，同一代次同状态重复投递不重复派单。查不到代次或快照就标未知并重查，不回退到旧代次。终端权限应限制在本代主题。
3. 代价是额外的登记和历史主题清理。确认旧会话及遗嘱都已结束后才能清理旧保留值。已有连接绝不复用新代次。没有可信登记时，不能凭收到的先后顺序确定当前连接。

采用上方独立环境和依赖，从仓库根执行。检查 shared 和 scoped 两行。

```sh
python3 labs/mosquitto-warehouse-last-will/snapshot.py "$(command -v mosquitto)"
```

```text
shared replacement=connected after-old-will=offline-unexpected after-current-loss=offline-unexpected
scoped replacement=connected after-old-will=online after-current-loss=offline-unexpected
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7、Paho MQTT 2.1.0、本机源码构建 Mosquitto 2.0.22。两次运行都先观察新上线，再关闭旧连接的 TCP，等旧遗嘱实际到达后才新订阅。第 2 代仍连接时，共享主题回放离线，分代主题回放在线。第 2 代也断开后，实时及再次新订阅均收到离线。原维护和异常断开用例通过。仅测不同 Client ID、预设代次、单节点回环连接。未测自动分配、授权、派单、旧主题清理、同 ID 恢复或重启持久化。[Mosquitto 遗嘱延迟实现](https://raw.githubusercontent.com/eclipse-mosquitto/mosquitto/v2.0.22/src/will_delay.c)

<a id="resume"></a>

## 为什么同一 Client ID 恢复了会话，监控有时仍会报离线？

**建议分开核对两个时间点。** 会话还在，只说明 broker 能恢复它。遗嘱可能在此之前已经发出。能容忍短断的仓库，可以让会话期限长于遗嘱延迟，留出恢复窗口。若必须记录每一次短断，应另存连接事件。不同 ID 交接参见[分代主题](#overlap)。

1. 在 [terminal](verify.py) 给每次连接重新设置 QoS 1 保留遗嘱。本例会话期限 60 秒。首次连接使用全新会话，异常断开后以同一 Client ID、`clean_start=False` 连接。仅在 CONNACK 成功后读取 `flags.session_present`。该标志为假时不能声称恢复成功。
2. 在 [resume](snapshot.py) 重新发布保留的 online 并等待确认。实际服务需要限次退避重连，按设备和状态变更去重。若旧遗嘱已送达，用恢复事件结束离线告警，保留中断历史。
3. 快组在 broker 记录旧 TCP 关闭后、3 秒遗嘱延迟内恢复。等 5 秒再发一条不保留的测试标记，核对实时订阅在标记前没有收到离线，再用新订阅核对保留值。慢组设置 1 秒延迟，等实际收到离线后才恢复。两组再次关闭新连接的 TCP，核对实时通知和迟到快照都变成离线。

使用上方依赖及独立环境，从仓库根运行，检查 resume-fast 和 resume-late 两行。快组未赶上窗口时断言会失败，先查本机负载和连接时序。

```sh
python3 labs/mosquitto-warehouse-last-will/snapshot.py "$(command -v mosquitto)"
```

```text
resume-fast session-present=1 old-will=0 snapshot=online next-loss=offline
resume-late session-present=1 old-will=1 snapshot=online next-loss=offline
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22 和 Paho MQTT 2.1.0，两次独立回环联调结果一致。原维护、保留快照和不同 ID 交接回归通过。只测主动关闭 TCP、手动重连和单节点运行期间的通知。会话提前到期见下节。未验真实网络黑洞、自动重连、重启持久化和外部派单。[连接处理源码](https://raw.githubusercontent.com/eclipse-mosquitto/mosquitto/v2.0.22/src/handle_connect.c) · [Paho 连接参数](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)

<a id="early-expiry"></a>
## 设置了 10 秒延迟，为什么不到 10 秒就通知离线？

[扫码枪离线监控](../../docs/scenarios/terminal-disconnect-status.md#early-expiry)需要短断缓冲时，同时检查会话期限和遗嘱延迟。会话先结束也会触发遗嘱。保留会话更久会占用 broker 资源，按可容忍的离线发现时间设定窗口。

在 [terminal](verify.py) 将旧连接的 `expiry` 设为 1 秒，`delay` 设为 10 秒。[expired_session](snapshot.py) 关闭 TCP 后，实时订阅先收到离线，迟到订阅读到保留的离线。用同一 Client ID、`clean_start=False` 在 10 秒内完成连接，确认会话标志为零，并核实 broker 的到期日志。重新上报 online 后，实时订阅和新的订阅都看到在线。

沿用上方独立环境，在仓库根运行并检查最后一行。

```sh
python3 labs/mosquitto-warehouse-last-will/snapshot.py "$(command -v mosquitto)"
```

```text
expired-session early-will=1 retained=offline reconnect-before-delay=1 session-present=0 refreshed=online
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22 和 Paho MQTT 2.1.0，两次独立回环联调通过。时间从主动关闭 TCP 前起算，只断言先后关系。实验依赖该版本的到期日志文本。生产重连应退避，重新登记遗嘱，按代次去重并用新上线结束旧告警。未验证业务订阅重建、告警系统、断网探测耗时和 broker 重启。

[官方会话清理实现](https://github.com/eclipse-mosquitto/mosquitto/blob/v2.0.22/src/session_expiry.c) · [到期测试](https://github.com/eclipse-mosquitto/mosquitto/blob/v2.0.22/test/broker/07-will-delay-session-expiry.py) · [MQTT 手册](https://github.com/eclipse-mosquitto/mosquitto/blob/v2.0.22/man/mqtt.7.xml)

<a id="restart"></a>

## 服务重启后，如何核实仓库终端现在还在线？

[终端监控](../../docs/scenarios/terminal-disconnect-status.md#restart)用于派工前，先把从磁盘恢复的 online 标为未知。沿用 [snapshot.py](snapshot.py) 的新订阅观察器，在 [restart.py](restart.py) 的 exercise 中接入监控和扫码枪。仓库根目录使用独立 Python 环境和支持持久化的本机 Mosquitto。

```sh
python3 -m pip install -r labs/mosquitto-warehouse-last-will/requirements.txt
python3 -B labs/mosquitto-warehouse-last-will/restart.py "$(command -v mosquitto)"
```

1. 启用 persistence，指定独立的 persistence_location，关闭周期保存。扫码枪带保留遗嘱上线，保留发布 online 并等 PUBACK。向本次子进程发 SIGUSR1，等数据库文件出现后在设备仍连接时终止该进程（SIGKILL）。用同一数据目录在新回环端口重启。此时没有设备连接，新订阅却收到 retain 标志为真的 online。
2. 监控在 warehouse/terminals/scanner-7 下订阅 reply。终端重连订阅 probe 后，监控以 QoS 1 发非保留的随机请求号，终端原样回送到 reply。classify 在 10 秒窗口内核对主题、非保留标志和请求号，匹配时清空待确认号。迟到的上轮回复不能确认，重复响应不续期。超时保留未知，退避后换新号再试。维护通知优先，取消待确认号。示例最后核对实时维护消息。
3. 生产按设备串行更新状态，监控断线后清空旧窗口，限制并发探活数量。示例仅用匿名回环端口，实际需限制探活和回复主题的写入者，随机号只用于关联。未验身份授权、集群切换、定时重试或维护与探活竞争。

2026-12-27，macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22、Paho MQTT 2.1.0。两次独立运行末行一致。过期分支用同一条真实响应传入已过期的截止值，未等待网络超时。

```text
restart retained=online before=unknown old=ignored expired=ignored fresh=online duplicate=ignored stop=maintenance
```

[持久化配置](https://raw.githubusercontent.com/eclipse-mosquitto/mosquitto/v2.0.22/man/mosquitto.conf.5.xml) · [存盘实现](https://raw.githubusercontent.com/eclipse-mosquitto/mosquitto/v2.0.22/src/persist_write.c) · [保留消息测试](https://raw.githubusercontent.com/eclipse-mosquitto/mosquitto/v2.0.22/test/broker/04-retain-check-source-persist.py) · [信号说明](https://raw.githubusercontent.com/eclipse-mosquitto/mosquitto/v2.0.22/man/mosquitto.8.xml)

<a id="periodic"></a>
## 终端心跳回复迟到误派工，怎么让在线状态按时失效？

**解决什么业务问题？** 扫码枪曾经回复过探活，之后只收请求不回业务应答。即使发布端收到 PUBACK，也不能一直把终端列为可用。

**建议怎么使用？** 复用[重启探活](#restart)的独立请求与回复主题。已有监控服务在同一事件循环内串行处理每台设备的计时、回复和维护指令。只需最后上报状态时可用保留消息，省去持续往返。多连接交接另需核对代次。

在实验目录用 [Probe](probe.py) 初始化单台设备。以下两个函数分别由现有调度器和回复处理器调用，sender 为已连接的 Paho 客户端。先确认订阅成功，再启动计时。

~~~python
from probe import Probe
from restart import PING, REPLY

probe = Probe(REPLY, interval=1.0, timeout=0.6)

def tick(sender):
    token = probe.poll()
    if token is not None:
        sender.publish(PING, token, qos=1, retain=False)
    return probe.state()

def on_reply(message):
    return probe.accept((message.topic, message.payload, message.qos, message.retain))
~~~

- 示例按单调时钟每秒最多发一次，终端向 REPLY 原样返回请求号，双方都不保留消息。每次只接受一个匹配回复，处理时距发起须小于 0.6 秒。上次成功的在线状态最多保持到上次发起后 1.6 秒。调度迟到不补跑，派工前重新读取 state()，未知时暂停。生产间隔按网络往返和容许的误判窗口设置。
- 监控断连或收到可信离线通知后调用 reset()，断连期间停发。维护指令调用 maintenance(True)，撤销未决请求。解除维护调用 maintenance(False)，从未知开始。维护标志仅保存在进程内，进程重启应先恢复维护策略。请求号只关联回复，需另做主题授权。
- 从仓库根在独立 Python 环境运行，mosquitto 为支持 MQTT 5 的本机可执行文件。脚本只启动临时回环实例。

~~~sh
python3 -m pip install -r labs/mosquitto-warehouse-last-will/requirements.txt
python3 -B labs/mosquitto-warehouse-last-will/verify_probe.py "$(command -v mosquitto)"
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、[Mosquitto 2.0.22](https://mosquitto.org/files/source/mosquitto-2.0.22.tar.gz) 本机无 TLS 构建、[Paho MQTT](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) 2.1.0。[测试](verify_probe.py)两次均实际等待应答窗口过期，随后在下一次探活中再次发送迟到回复，末两行一致：

~~~text
probe online -> silence=unknown late=ignored retry=online duplicate=ignored
maintenance pending=cancelled reply=ignored resume=unknown fresh=online reset=unknown
~~~

维护消息先到，随后同一请求的真实回复被忽略。连接重置分支直接调用 reset()。未测真实扫码枪、网络黑洞、大规模轮询、集群切换或实际派工。

<a id="fleet"></a>
## 掉线终端反复探活拖慢正常设备，怎么控制发送频率？

**解决什么业务问题？** 三台扫码枪都到期，B 连续不应答。A、C 要继续刷新，B 保持未知，直到有效回复。迟到的旧请求号或错发到其他终端主题的回复不能恢复在线。

**建议怎么使用？** 在单个监控事件循环复用 [Fleet](fleet.py)，每个可信终端根主题对应一个 [Probe](probe.py)。先订阅回复并恢复维护标记，再开始轮询。沿用[单终端](#periodic)的非保留请求与回复契约。在实验目录导入，sender 为已连接的 Paho 客户端：

~~~python
from fleet import Fleet

roots = ["warehouse/terminals/" + key for key in "ABC"]
fleet = Fleet(roots, batch=1, gap=0.08, interval=0.8, timeout=0.55, max_interval=2.4)

def tick(sender):
    for topic, token in fleet.poll():
        sender.publish(topic, token, qos=1, retain=False)

def on_reply(msg):
    return fleet.accept((msg.topic, msg.payload, msg.qos, msg.retain))
~~~

- 串行处理 tick 与回复。每批最多发一条，两批选择时间至少相距 80 毫秒。额度用完后下批从下一台开始，跳过维护和未到期设备。限制的是调度请求数，不限制 MQTT 重传或实际网络吞吐。每次最多扫描整份设备清单。
- 以发起时刻为基准，超时后间隔翻倍，最大 2.4 秒。及时回答后恢复 0.8 秒。队列等待不会延长在线证据。正常时所有设备一轮的批次数乘以批间隔应小于正常周期，并留出处理和网络余量。容量不足会使健康设备显示未知，不能靠延长旧回复有效期掩盖。
- 发布失败时不立即循环重发，按未收到回复处理。监控断连后暂停发送并调用 fleet.reset()。按根主题调用 fleet.devices[root].maintenance(True) 或 state()。恢复订阅后重新确认，不能凭保留上线消息派工。

按[周期探活](#periodic)准备依赖，在仓库根执行：

~~~sh
python3 -B labs/mosquitto-warehouse-last-will/verify_fleet.py "$(command -v mosquitto)"
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22 本机无 TLS 构建、[Paho MQTT](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) 2.1.0。[三终端脚本](verify_fleet.py)两轮末尾均为：

~~~text
MQTT scanners=3 batch=1 gap>=79ms A+C online while B silent
B retry>=1.59s then>=2.39s stale+wrong-topic rejected recovered<1.6s reset=unknown,unknown,maintenance
~~~

真实回环消息，测试进程控制三组收发客户端。在 B 第三次探活时检查 A、C 在线。输出是调度间隔断言的界限。重置直接调用 reset，未模拟网络黑洞，未验多监控实例协调、真实终端、集群或大规模负载。
