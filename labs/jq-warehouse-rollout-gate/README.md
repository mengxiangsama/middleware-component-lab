# jq 发布门禁先核对完整的仓库实例集合

## 这个组件在项目中解决什么问题

仓库发货服务滚动发布后，需要确认东仓、西仓实例都已就绪且在新版本。如果只用 `all(.items[]; .ready == true)`，当监控误返回空列表时也会通过。jq 可以同时验证输入的完整性、预期身份、版本和就绪状态，并通过命令退出码阻断发布。

## 怎么使用

1. 准备 jq 1.7。在 CI 中从可信的部署清单得到**预计实例或仓区标识**和版本，不能把探测返回的数据自身当成预期。把一次查询结果作为单个 JSON 对象交给 [gate.jq](gate.jq)，包含 `revision` 和 `items`；每项有 `id`、`revision`、布尔 `ready`。
2. 用 `-s` 检查输入确实只有一个 JSON 值，然后验证所见 ID 排序后与预期完全一致，再检查状态和版本。 `-e` 让 `false`、无结果或解析失败以非零退出。生产中获取 JSON 的步骤也须先判定成功。
3. 把非零退出视为阻塞，保留脱敏的失败输入供排查，不自动以「无数据」放行。实际 Kubernetes Deployment 的 Pod 名称会变化，预期身份应从该业务的清单或发布目标派生，不照搬这里的固定 ID。

最小调用（命令单独接收已经获得的 JSON 文件）：

```sh
jq -e -s --arg revision r24 --argjson expected '["east-1","west-1"]' \
  -f labs/jq-warehouse-rollout-gate/gate.jq snapshot.json
```

## 怎么核对结果

```sh
sh labs/jq-warehouse-rollout-gate/verify.sh
```

Debian 13 x86_64 云电脑、jq 1.7 实跑。合法双仓即使输入乱序也放行。空集合、缺一个仓、旧版、重复、`"true"` 字符串、空输入、多份快照及坏 JSON 均阻断。反例中单独的 `all()` 读到空集合返回 true。

此实验验证 JSON 判定与退出码，不访问集群，也不证明数据足够新或真实服务能接单；生产应独立验证快照时效和请求语义。

- [jq 1.7 官方手册](https://jqlang.org/manual/v1.7/) · [jq-1.7 官方测试](https://github.com/jqlang/jq/blob/jq-1.7/tests/jq.test)
