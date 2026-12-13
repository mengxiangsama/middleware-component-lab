# 注册成功通过 CDC 发优惠券

**解决什么业务问题？** 一次写入两名新用户，Canal 的一条 INSERT 消息可包含多行。只读 `data[0]` 会漏发；第一张已落库后整条消息被重投，又可能重复发给第一人。字符串 ID 不能直接强转成 Long，也不能走浮点转换。

**建议怎么使用？** 已部署 MySQL、Canal 和 RocketMQ 且活动允许异步发放时，在 Java 消费端先确认来源库表、事件类型和整份行数据；逐行按十进制转成精确 ID，按「活动＋会员」唯一键落库；全部行完成才确认消息。发生可重试故障，将失败交给 Broker，重投继续补齐缺发的行。

| 路径 | 适合何时 | 证据和限制 |
| --- | --- | --- |
| Canal Flat JSON + RocketMQ + MySQL 发券 | 已有 CDC，注册服务不用直接调用券服务；接受短暂延迟和故障后的补发 | [真实回环链路](../../labs/canal-rocketmq-shipment-replay/README.md#signup-coupon-retry)；不是云 ONS 或 Spring 适配器 |
| 注册同库写活动发券记录或显式 Outbox | 需要表达「仅注册成功、且符合某一版活动」的业务含义，或 CDC 刚上线时没有历史起点约定 | 可参考[事务内发货 Outbox 的组织方式](shipment-outbox-event.md)，不是注册发券联调；外部券平台仍需请求标识、结果查询与对账 |

接入：注册表提交 → Canal 只订阅目标表并输出 Flat JSON → RocketMQ Java 并发监听器 → 发券库。示例一条券记录同时承载发放与唯一性；若还写券资产、流水等，在同一数据库事务完成这些变化。不要按消息 ID 判业务重投；不要按当前时间给迟到事件选新活动。真实规则还要固定活动适用范围与版本，记录不可重试的坏数据和人工处理结果；不能遇到坏行就静默 ACK，也不要无限重试。

执行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-signup-coupons`。核对两条不同的大整数仍精确；首尝试只提交第一张，实际 Broker 重投补第二张，另发同内容不增加券，源回滚用户不发券。未验证线上历史、Spring/Hutool、活动名单、生产吞吐或渠道。
