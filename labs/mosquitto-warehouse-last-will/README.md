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
