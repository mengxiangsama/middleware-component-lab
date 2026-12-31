# 仓库终端断线后，新打开的监控仍显示在线

## 解决什么业务问题？

扫码终端断开连接，现场监控已收到离线通知，交班后新开的大屏却把它列为可用。目标是异常断开被识别后，新订阅与实时订阅都显示离线，计划停机另显示维护。

## 建议怎么使用？

已有 MQTT 5、只需最后状态且新旧连接不会重叠时，给每台终端固定一个状态主题，保留上线、异常离线和维护三种状态。只需要实时告警时可以沿用[普通遗嘱](../../labs/mosquitto-warehouse-last-will/README.md)，不提供迟到快照。只需限制旧值寿命可参考[保留消息过期](../../labs/mosquitto-warehouse-retained-state/README.md)，过期后应显示未知，不能据此判断断线原因。需要追溯每次断线时另存事件历史。

## 接入与恢复

1. 终端连接前由 Paho 在 `warehouse/terminals/<id>/status` 注册 QoS 1 的保留遗嘱。连接成功后在同主题发布保留的 online。Mosquitto 在检测异常断开后按遗嘱延迟和会话期限处理离线。本例分别为 1 秒和 60 秒，断网检测本身也需要时间。
2. 正常停机先发布保留的 maintenance，等 PUBACK 后发 DISCONNECT。确认超时先检查连接并重试相同状态，不能直接假定维护成功。若断开前失败，需核对维护工单和新连接状态。
3. 监控订阅后按终端覆盖当前值，重复状态不重复派单。丢失快照显示未知并请求终端重报。终端重连要刷新上线。快速重连可能取消延迟遗嘱，多个连接也可能互相覆盖。遇到并发写入应由权威服务按连接代次核对后再发布快照，新监控单看最后一条无法判断新旧。权威服务重新发布未实测。若能直接查当前代次，可用下方的独立主题。

<a id="resume"></a>
## 扫码枪短断又连上，要不要发离线告警？

**允许短暂抖动时，给遗嘱留出重连时间。** 终端沿用唯一的 Client ID，连接前登记延迟遗嘱，设置比延迟更长的会话期限。断线后用 `clean_start=False` 恢复会话，检查 CONNACK 的 `session_present`，重新发布保留的上线状态。代价是真正离线也要等待。需要尽早发现断线时缩短延迟；两个不同 ID 交接改用[分代主题](#overlap)。

会话恢复成功也可能已经发过离线通知。监控收到新上线后应更新当前值，已有告警按事件记录核销，不能仅凭会话标志删除历史。恢复失败时先核对身份和当前连接，重新建立状态，避免把旧保留值当作在线证明。

[接入、运行和两组输出](../../labs/mosquitto-warehouse-last-will/README.md#resume) · [重连验证](../../labs/mosquitto-warehouse-last-will/snapshot.py)。2026-12-25，Mosquitto 2.0.22 与 Paho 2.1.0。两组都恢复了原会话，只有快组未见旧遗嘱。两组再次异常断开都收到新遗嘱。未实测真实派单和 broker 重启。

<a id="early-expiry"></a>
## 遗嘱延迟还没到，扫码枪怎么已经报离线？

先看 broker 是否已结束旧会话。要容忍短断，让会话期限长于遗嘱延迟，并给重连留余量。若必须快速释放会话，就要接受可能提前发出离线通知。与[会话仍在的重连](#resume)对照，标志为零时按新会话重建所需订阅、重新发布保留上线并核对快照。仅凭标志不能断定到期原因。

2026-12-25，Mosquitto 2.0.22 与 Paho 2.1.0 联调。会话期限 1 秒，遗嘱延迟 10 秒。同号在延迟内重连，旧遗嘱已经送达，新会话上线后大屏快照恢复。[连接配置](../../labs/mosquitto-warehouse-last-will/verify.py) · [断线与恢复断言](../../labs/mosquitto-warehouse-last-will/snapshot.py) · [命令、证据与限制](../../labs/mosquitto-warehouse-last-will/README.md#early-expiry)

<a id="overlap"></a>

## 新终端已经上线，旧连接掉线却让大屏报离线

**两个 Client ID 代表同一设备的新旧连接时，给每次连接分配独立的状态主题。** 旧连接即使晚断，也只能改自己的保留值。监控从可信登记服务取得当前代次，订阅对应主题。切换期间若没有确认新状态，显示未知并重新核对登记。单一固定主题更简单，适合不会发生交接重叠的设备。

沿用下方依赖及 [snapshot.py](../../labs/mosquitto-warehouse-last-will/snapshot.py) 命令，核对[交接对照和边界](../../labs/mosquitto-warehouse-last-will/README.md#overlap)。2026-12-25 本机 Mosquitto 2.0.22 和 Paho 2.1.0 实测，旧连接异常断开后，共享主题误报离线，分代主题仍显示在线。当前连接再断开，两种方案都收到离线。本组预先指定当前代次，未接真实登记服务。同一 Client ID 见[会话恢复对照](#resume)。

## 单连接方案的运行与证据

在仓库根目录使用独立 Python 环境，将支持 MQTT 5 的 mosquitto 加入当前终端 PATH。脚本只启动回环地址的临时服务，禁用持久化。

```sh
python3 -m pip install -r labs/mosquitto-warehouse-last-will/requirements.txt
python3 labs/mosquitto-warehouse-last-will/verify.py "$(command -v mosquitto)"
python3 labs/mosquitto-warehouse-last-will/snapshot.py "$(command -v mosquitto)"
```

2026-12-24 使用 Mosquitto 2.0.22、Paho MQTT 2.1.0 实测。[原遗嘱测试](../../labs/mosquitto-warehouse-last-will/verify.py)验证正常断开和异常断开。[快照对照](../../labs/mosquitto-warehouse-last-will/snapshot.py)中，非保留遗嘱导致新订阅读到 online，保留遗嘱后读到 offline-unexpected，正常停机读到 maintenance。仅覆盖单节点运行期间的连接关闭和新订阅，未验证持久化恢复和跨连接乱序。

[依赖](../../labs/mosquitto-warehouse-last-will/requirements.txt) · [命令、版本、输出和官方资料](../../labs/mosquitto-warehouse-last-will/README.md#late-monitor)

<a id="restart"></a>

## 消息服务重启后扫码枪还没连回来，大屏怎么已经显示在线？

**先显示未知，核实当前连接后再恢复可用。** 保留消息可以跨重启恢复，原连接的遗嘱未必替换了旧 online。只做历史展示时标明最后上报时间即可。派工需要更及时的判断时，在监控重连后主动探活，代价是额外往返和终端改造。终端只能单向上报时可等下一次可信心跳，期间暂停派工。

监控重新订阅后为每台设备生成限时请求，终端在独立主题回送请求号。只接受当前窗口的匹配回复一次，过期、重复和历史回复不刷新状态。当前探活不能保证派工时仍在线。持续展示可用性看[定期复查与维护优先](#periodic)。多个连接交接还要[核对代次](#overlap)。

[重启与核实代码](../../labs/mosquitto-warehouse-last-will/restart.py) · [配置、命令与结果](../../labs/mosquitto-warehouse-last-will/README.md#restart)。2026-12-27，Mosquitto 2.0.22、Paho 2.1.0。两次回环测试均从磁盘恢复旧 online，当前回复才确认在线。未接真实扫码枪或调度系统。

<a id="periodic"></a>
## 扫码枪探活成功后又断网，旧回复会让它重新接单吗？

**解决什么业务问题？** 一次回复只能证明当时能应答。终端程序卡住时 MQTT 连接可能还在，下一次探活超时后应暂停派工。维护期间的旧回复不能重新启用设备。

**建议怎么使用？** 设备能双向通信、需要持续确认时，在监控端给每台终端维护一个[探活状态](../../labs/mosquitto-warehouse-last-will/probe.py)。由事件循环定期检查，超时显示未知，只在当前请求及时收到匹配回复时恢复在线。维护优先于回复，解除后重新确认。多个终端同时到期时可[分批探活](#fleet)。只需异常断开告警时沿用遗嘱，重启后只查一次可选[单次探活](#restart)。

[命令与证据](../../labs/mosquitto-warehouse-last-will/README.md#periodic) · [回环联调](../../labs/mosquitto-warehouse-last-will/verify_probe.py)。2026-12-31 本机 Mosquitto 2.0.22、Paho MQTT 2.1.0 实测连接仍在但不应答、迟到和维护竞争。没有实测物理断网或派工系统。

<a id="fleet"></a>
## 大屏重连扫码枪同时探活，怎样避免无应答终端占满发送额度？

**解决什么业务问题？** 监控重新订阅后，所有终端都需要确认。一台持续不答时，仍要让其他设备及时刷新，避免向整批设备同时发请求。

**建议怎么使用？** 单监控实例、设备清单固定时，让 [Fleet](../../labs/mosquitto-warehouse-last-will/fleet.py) 轮流选择到期设备，限制每批数量与批次间隔。每台设备的[探活状态](../../labs/mosquitto-warehouse-last-will/probe.py)独立计算超时和退避，恢复后回到正常周期。代价是失联终端恢复后可能要多等一段时间才能确认。设备少且重连瞬时流量可接受时，沿用[单台定期复查](#periodic)。

[配置、运行与证据](../../labs/mosquitto-warehouse-last-will/README.md#fleet) · [三终端测试](../../labs/mosquitto-warehouse-last-will/verify_fleet.py)。2026-12-31，Mosquitto 2.0.22、Paho MQTT 2.1.0 本机回环实测，未做生产容量评估。
