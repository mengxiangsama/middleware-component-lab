# 业务场景方案库

先按业务问题找场景，再比较方案。只有链接到真实运行证据的范围才能说已验证。

| 场景标识 | 业务场景 | 关键词与常见说法 |
| --- | --- | --- |
| card-price-as-of-day | [卡价日末估值与历史报价](card-price-as-of-day.md) | 日末卡价；当天无新报价；沿用上次价格；无报价不是零元；晚到历史报价修订；北京时间日末；补录卡价影响后面几天；日末估值保留上次发布 |
| card-price-precision | [卡价小数精度与回填](card-price-precision.md) | 卡价四位小数；扩列不恢复旧精度；前后价与独立变动额；Decimal 整数范围 |
| card-grade-return | [卡片同评级涨跌与最新价分档](card-grade-return.md) | 卡片不同评级混算；同评级涨跌；最新价分档；500和1000重复入档；跨价格档前价；卡价 JSON；挂牌不算成交；美元缺值；无时区日期；挂牌状态被覆盖；卡价重复字段；同一成交两个价格；行情重复Items变空页；卡价跨页重复成交；行情并发重试；同一成交号改为挂牌；行情整页回滚；成交号改价冲突；行情入库1062；成交回执与原表不符 |
| visit-pv-uv | [首页访问量与登录人数](visit-pv-uv.md) | 首页访问；未登录访问次数；跨天登录人数；日 UV 不相加；北京时间筛选；ClickHouse 埋点精确人数；22.8 日期汇总行错位；同名功能排序；功能编号跨入口冲突；合并点击口径；埋点重投误判冲突；唯一键重复但旧快照查不到；埋点修正改日期；物化视图旧 UV；埋点同版本冲突；一个事件两个页面；同版游客和会员；看板拒发保留旧版；修正批次重放；首页看板缺了一天；零访问和采集断档；访问趋势补零；埋点清单对账；等量漏撤销；日 UV 不变区间变化；更正事件重建精确状态；旧状态追加残留 |
| daily-sales-day-boundary | [销售日报的日界与范围](daily-sales-day-boundary.md) | 北京时间销售日报；凌晨金额串日；08:00切日；时间戳取模；日期补零；原始时间范围；实读行数；收款生效日；退款发生日；回调到达日；毫秒时间戳；跨来源同一笔收款；金额相同但不同交易；商城收银台重复计入 |
| signup-payment-ltv | [新客首日消费与累计 LTV](signup-payment-ltv.md) | 首日消费总额；人均 LTV；D0总额与LTV0；累计到次日；注册人数分母；双来源支付覆盖；累计 LTV1 比 LTV0 更低；固定同一批注册队列；最远天数共同覆盖 |
| signup-cohort-retention | [注册队列留存真零与待统计](signup-cohort-retention.md) | D30留存；待统计不是0%；精确第N天；跨月访问；活动批次完成；汇总分母 |
| dormant-user-return-payment | [沉默回流付费](dormant-user-return-payment.md) | 沉默30天回流付费；30个完整无访日；回访后成功收款；LAG保留跨月访问；断档不是沉默；注册后首次访问并付费；延迟首访；注册日覆盖缺口 |
| first-payment-cohort | [首次付费统计与补录](first-payment-cohort.md) | 新增付费人数；全站首付；品类首付；历史补录；首付日期重算；接收截止；当天注册付费；并发补录；影响日期；首付日不能被晚单推后；首付日报旧任务覆盖；补录后发布新版本；错误支付撤销首付后移；最后有效付款撤销归零；补录和撤销同时改首付；争锁顺序不同影响日期不同 |
| box-list-price-view | [盲盒列表按当前访客显示和排序](box-list-price-view.md) | 盲盒列表游客显示零元；公开促销价和券后价；列表价格排序不一致；真零券后价；退出后恢复公开价；相同列表地址会员价缓存；退出后旧验证标记；先分页漏掉低价箱子；会员价排序续页；报价变动游标重复；变价旧续页要求重刷；续页代号与行同快照 |
| catalog-sku-price-publication | [商城 SKU 价格发布](catalog-sku-price-publication.md) | 未定价 SKU；扩列后默认零价；商城推荐最低价显示零；占位零与真实零价；旧价格回填覆盖新价；无可展示价格；未定价放最后；真实零价和空价翻页；跨进无价区；Java 接口把无价变零元；Jackson 显式空价；下架后接口不显示免费 |
| product-title-search | [商品标题搜索与批量导入纠错](product-title-search.md) | 商品改名后旧词仍命中；搜旧词返回新标题；商品替换导入漏删旧词；改用UPSERT后旧标题仍命中；商品索引检查通过仍误命中；核对商品外部内容表；商品索引重建提交繁忙；商品索引重建回滚；商品标题子串搜索；中文商品名片段搜不到；已有商品缺历史索引；商品标题全文检索；商品关键词和有货过滤；站内搜按价格排序；FTS5商品标题；商品旧关键词搜出改名后的结果 |
| catalog-sku-copy-identity | [批量复制 SKU 的身份与冲突](catalog-sku-copy-identity.md) | 复制 SKU 的长 ID 加 10；同条码两个 SKU；目标主键冲突整批回滚 |
| box-visit-sales-scope | [箱子访问与实付口径](box-visit-sales-scope.md) | 箱子筛选有实付却零访问；详情事件没有箱子键；箱子访问未知与零；页面访问和订单维度不同；箱子转化归因；箱子改分类历史金额；当前目录与下单时分类；分类历史缺失或重叠；箱子详情点错行；长箱子编号JSON舍入；文本维度与原值筛选 |
| box-gift-transaction-boundary | [箱子发布与奖品事务边界](box-gift-transaction-boundary.md) | 箱子发布失败奖品还在；奖品查询读旧版；接口 REQUIRES_NEW；Spring 自调用事务；奖品关联一起回滚；REQUIRES_NEW 取连接超时；并发箱子发布占满 Hikari；AFTER_COMMIT 插入成功未落库；发布审计另开事务 |
| login-session-availability | [Redis 登录会话故障与恢复](login-session-availability.md) | Redis登录挂了；登录态不可用；Redis故障重新登录；会话丢失；退出失败重试；退出后恢复旧RDB；退出成功又恢复登录；只退出一台设备；恢复快照后只有会话表记录；退出只删了会话表；会话表锁超时；会话表文件丢失；Redis和会话表一起回退；503不清登录态；跨实例登录；登录写入响应丢失；退出删除响应丢失；退出503却已失效；登录写入超时；鉴权读取超时；会话查空和超时；退出超时重试；Spring Session 过滤器503；停库保留登录Cookie；恢复旧草稿 |
| stock-display-out-of-order | [商品下架与旧库存消息](stock-display-out-of-order.md) | 商品下架；旧库存消息；库存展示防乱序；冷缓存回填；迟到回填；缓存版本；漏掉下架消息；旧热键不续期；Broker 停机下架；JetStream 补投；多仓库存合计；按仓比较版本；仓级库存乱序；多仓冷键回填；西仓版本仍落后；旧加载标识拒绝；库存下架 PubAck 丢失；过窗口重发旧库存版本；Redis 恢复旧 RDB；恢复后下架又显示可售；跨仓调拨总库存跳变；调拨完整快照 |
| clickhouse-product-current-version | [ClickHouse 跨分片商品当前版本](clickhouse-product-current-version.md) | FINAL旧库存；ClickHouse排序键含库存；跨分片旧版本；先选版本再滤删除；DTS落表排查；库存同版在售和删除冲突；合并后库存冲突消失；同版库存不同保留原始事件；删除标记异常库存为空；已知库存不能当总数；库存更正重复投递；旧在售迟到不复活 |
| checkout-stock-reservation | [下单结算抢最后一件库存](checkout-stock-reservation.md) | 最后一件库存；下单超卖；购物车并发结算；缺货回滚；同一结算请求；MySQL扣库存；下单关单同表；旧结算请求不重开；扣库存锁超时；下单死锁重试；1205/1213；提交断线；08S01；按原键查订单；每日限购并发；跨天取消还原日；重试键不代替额度；购物车改数量；旧结算报价拒绝；已受理同键回原单 |
| coupon-scoped-threshold | [限品优惠券门槛](coupon-scoped-threshold.md) | 限品优惠券；指定商品券；整车满百；凑满减；按商品范围算门槛；SPU 优惠券；两行同价；改价复算；同券并发下单；核销后失败回滚；一张券叠全单满减；小券比大券便宜；不选优惠券更省；满减规则变更；旧报价不核销；手选券不替换；运营改券门槛或适用 SPU；券和满减一起改版；旧活动与新券拼价；可用不可用重复；指定商品还差多少；排队时优惠券到期；锁后再判有效期 |
| coupon-wallet-expiry | [券包到期后不消失](coupon-wallet-expiry.md) | 券包到期后消失；未用券到期进历史；券状态没更新；券包列表和总数同口径；优惠券过期边界 |
| draw-window-candidates | [前后 N 次活动候选](draw-window-candidates.md) | 前N次后N次参与候选；同一人多次参与只一份资格；先取事件窗口再按人去重；缺序不封版 |
| localized-promotion-template | [活动提示模板热更新](localized-promotion-template.md) | 印尼语金额分隔符；活动文案占位符热更新；坏模板保留上一版；丢失剩余消费金额；Nacos活动文案；横幅和详情混版；重发旧文案；新订阅读到旧版；活动文案重复键；重启后活动文案回退；配置写到一半；旧文案备份覆盖；两个文案进程争写；恢复旧文案备份；独立版本记录；完整备份导致文案回退 |
| warehouse-quota-reload | [仓区配额热更新](warehouse-quota-reload.md) | 仓区配额；必填层；默认限额；重复仓库键；错误配置保留旧配额；两仓YAML只更新一份；拣货配额混版多拣；仓区配额发布中断重发；冷启动缺配额清单；旧配额线程晚到；拣货跨版少拣；YAML配额被解析成80；仓区配额只收十进制；整套仓区配置恢复旧备份；拣货重启核对批准版；拣货登记前配额收紧；配额批准键重建；仓区配额并发发布；两仓配额同版不同内容；拣货候选已落盘未获批；配额发布进程中断；配额批准后发布者退出；重交配额不改批准键；已批准的仓区文件损坏；配额文件坏后查原回执；拣货尝试号并发登记；拣货登记丢回复查原计划；配额审批失联暂停新计划；整版发布；活动指针；请求不混读；仓区配额旧版回收；跨连接持有旧配额；拣货进程异常退出；原尝试终态 |
| activity-candidate-filter | [合成活动候选查空](activity-candidate-filter.md) | 合成商城候选为空；Wrapper 跳过 IN；上游没有命中却查到全部；浏览与候选过滤；合成活动分页返回全部；活动selectPage总数为0；活动总数与列表不一致；活动计数后下架；活动第二页为空；活动空候选分页；活动页码越界；候选全过期 |
| invite-contribution-ranking | [邀请贡献榜翻页](invite-contribution-ranking.md) | 邀请记录；月贡献榜翻页；付款后排名上升；已付未付筛选；固定榜单版本；本月已消费未消费；消费有金额但佣金为零；邀请列表按佣金排序；消费列表固定页码；邀请榜旧版回收不能续页；刷新回新版第一页；邀请榜清理不能删现行版；发布和回收争锁；退役后留存窗口；邀请月榜已消费退回待统计；版本号更大付款却不见了；邀请消费榜发布争锁；月榜发布3572；邀请榜发布回滚后重试；首次发布晚到覆盖邀请榜 |
| repeatable-reward-claim | [循环任务领奖重试](repeatable-reward-claim.md) | 循环领奖；同一次点击重试；固定领取轮次；累计够领多轮；领取回执；110/20；发奖写一半回滚；进度事件重投；不同来源事件同号；错误解锁轮次；作废仍占唯一键；作废轮不自动补发；外部积分已到账但回包丢失；查原发放号不跨轮；领奖有流水但没加分；积分账户缺失仍推进轮次；领奖余额少加；发奖更新一行但增量不对；领奖旧流水缺入账凭证；恢复积分账户后原号重提 |
| loyalty-grant-reconciliation | [手工补发积分对账](loyalty-grant-reconciliation.md) | 手工补发积分；余额增加却没有流水；补发资格不存在；写流水零行；补发编号冲突；补发原键重跑 |
| commission-settlement-replay | [佣金结算重放](commission-settlement-replay.md) | 佣金结算重放；待结算转可提现；结算两条流水；月底佣金多一分；MySQL佣金结算；InnoDB双流水；JDBC受影响行数；MySQL结算锁超时；未发放摘要不计总数；佣金发放分页；结算同日游标；推广关系切换后回调晚到；按实付时点计提；原付款号不重复给另一人；佣金对账导出；补录后固定清单；最大ID不是提交顺序；部分退款冲回待结算佣金；累计退款重算净佣金；退款和佣金结转竞争 |
| payment-notify-idempotency | [支付回调重复与冲突](payment-notify-idempotency.md) | 支付回调重复；支付重复通知；重复通知但改了金额；同一事件异额；重复履约；回调幂等；TRADE_CLOSED；已付后全退；退款对账；支付宝App支付串；查单交易不存在；释库后迟到付款；同笔支付换通知 ID；同单第二笔收款；按渠道交易号去重；支付宝回调签名有效但商户不符；验签通过仍要核对订单金额；交易号大小写；MySQL 排序规则误判重投 |
| partial-refund-budget | [一笔付款多次部分退款](partial-refund-budget.md) | 部分退款并发；退款总额超实付；退款额度预占；退款结果未知不释放；换退款号重试；商品行分次退；优惠分摊后部分退款；退款一分钱尾差；退款未决重启恢复；退款冻结报错仍占额；退款结算只改了申请状态；退款结算H2报23513；退款误提交调用方事务；H2文件库退款；H2退款进程强停；退款冻结提交后消失；退款成功结算退回未决；退款SIGKILL后核账；H2退款WRITE_DELAY；退款冻结提交断线；H2退款90067；退款结算提交回复丢失；退款本地补账防重复；退款断线后申请缺失；退款没有未发送凭据；重启不重算退款；退款任务中断；过期接管查原号；旧退款回执拒写；退款HTTP回包丢失；查单404不释放；支付宝累计退款金额；EasySDK按原退款号查单；退款查单差一分；退款查单退避；查满三次转人工；转人工仍占退款额度；支付宝验签接 MySQL 退款台账；退款进程强停查原号；首发前强停不释放额度 |
| signup-coupon-cdc | [注册发券 CDC](signup-coupon-cdc.md) | 注册发券 CDC；Canal data[0] 漏券；一条 INSERT 多会员；字符串会员 ID；第一张已发重投补第二张；注册坏 ID 半批发券；发券坏消息死信 |
| wallet-redemption-reversal | [积分兑换撤销返还对账](wallet-redemption-reversal.md) | 积分兑换取消；按原扣账对账；魔鱼石撤销；按现价多返；积分返了两次；扣账流水缺失；积分撤销只返一次；积分返还与余额回滚；两笔不同兑换同钱包返还；两条返还流水余额少了；返还在途又兑换；扣积分等待钱包锁；余额不足也回原扣分成功；旧兑换请求不能因后续到账变成功；余额不足最终回执；兑换断线查原号 |
| wallet-bag-segment | [钱包余额和背包可兑换价值筛选](wallet-bag-segment.md) | 魔鱼石余额加背包；总值严格大于5000；兑换中人群误判；余额与背包快照；兑换分开提交；同笔两边齐才发布；后来的兑换先到齐 |
| order-unpaid-timeout | [未付款订单到期关单](order-unpaid-timeout.md) | 未付款；未支付；订单超时；超时关单；自动关闭订单；付款和关单；释放预留库存；MySQL订单关单；多个SKU归还；JetStream到期唤醒；RocketMQ延时关单；漏发补扫；坏订单卡队列；固定截止时间分页；按实际预留归还；共享SKU不误还；坏单退避；关单待人工；修复后重入；未付款关单退券；旧关单误退新单券；退券不续期；JetStream 重投耗尽；最大投递次数后补扫；关单告警处理器离线；重启补看关单告警；关单告警原消息缺失；到期提醒正文已删；关单事后建告警流；Quartz 错过触发仍占库存；跳过旧点后独立补扫；Quartz 关单进程被杀；Quartz 重启重复还库存；并行补扫跳过支付锁；跳锁返回空也要补扫；先领单再锁库存超时 |
| registry-image-platform | [目标仓库镜像架构](registry-image-platform.md) | 目标仓库架构；amd64 与 arm64；镜像索引；单 manifest；tag 覆盖；OSS 镜像归档；嵌套镜像索引；外层没有amd64；镜像缺少platform；直接匹配和嵌套并存；镜像逐层核对；唯一amd64路径；同一镜像多条路径；多个amd64候选；子索引被清理；镜像分支404恢复；amd64 镜像入口起不来；镜像里 helper 架构不对；入口脚本 CRLF |
| java-ci-maven-bootstrap | [Java CI Maven 启动检查](java-ci-maven-bootstrap.md) | Maven Wrapper下载失败；Java测试没有开始；Maven发行包校验；Wrapper冷启动；解包缓存没有重新校验；POM解析错误；发行包下载有限重试；依赖缓存命中仍下载失败；Maven Central 一直 429；Apache 归档同摘要 |
| carrier-create-unknown | [快递下单结果未知](carrier-create-unknown.md) | 快递下单超时；换单号重试；承运商查单；顺丰8016；主子运单；应答丢失；同引用不同运单；运单回执冲突；分类运单集合重放；快递下单进程被强停；Worker重启查原单；发送前中断查空；运单冲突待核查；重启后运单冲突丢失；冲突回执重复入库；运单冲突写入失败；运单回执收件箱；运单冲突提交前强停；运单回执首次入库失败；查单回执待处理；运单回执首次收件前中断；第二份运单回执重投；快递复查消息先于绑定；运单收件后未确认；运单回执待确认归零；运单冲突仍待核查 |
| shipment-reconciliation-freshness | [发货对账结果时效与缺报](shipment-reconciliation-freshness.md) | 仓库对账零差异过期；发货对账任务没跑；对账重推旧结果；业务完成时间和推送时间；分仓对账缺报；未匹配单数为零；对账网关停机；对账网关重启丢指标；同仓多组对账指标；对账指标重复分组；Pushgateway对账；对账成功时间在未来；对账任务退出后看板仍是零；后一个班次成功掩盖漏跑；逐班次对账回执；缺回执不等于零 |
| shipment-task-lease-recovery | [发货任务超时重领](shipment-task-lease-recovery.md) | 发货任务超时；Worker失联；超时重领；旧回执；迟到ACK；消费组接管；发货落库未ACK；接管早于数据库租期；Redis加PG发货回写锁超时联调；Redis接管后回写55P03；发货回执插入失败能否ACK；23514回滚保留待确认；MySQL 单库租约；PostgreSQL发货租约；回执等锁时过期；发货回写55P03；等锁跨过到期；旧 Worker 拒绝回写；发货提醒被裁剪；pending归零但未做；Redis无正文MySQL补扫；Redis 重启丢 Stream；发货旧RDB回退；已确认发货提醒又出现；快照后发货提醒丢失；消费组还在但漏发货；发货DONE与回执不符；恢复时保留发货待确认；消费组重建；旧 ACK 确认新消息；XAUTOCLAIM 空批；接管游标；下一趟复扫；MySQL发货续租；续租等锁跨期；过期旧租约复活 |
| shipment-outbox-event | [发货落库后发布事件](shipment-outbox-event.md) | 发货落库；待发事件件数；触发器与事件内容；发货Outbox；出库后发消息；MySQL发货事件；发了没标记；Outbox重投；同事件件数冲突；binlog事务边界；发货CDC断点；Canal多行变更；RocketMQ发货重投；Canal回滚行不发送；Canal重启续读；meta.dat 位点；Canal位点未刷新重发；Canal按库表分Topic；Canal动态Topic；发货库存消息分流；Canal默认Topic；binlog 轮转偏移变小；旧日志清理拒绝跳读；Canal 空目录；重启后只收到新消息；从备份 meta.dat 恢复；补回漏发事件；Canal 位点备份截断；恢复前校验 meta.dat；Outbox 自增水位漏事件；发货晚提交；从待发状态重新扫描；已签收又收到旧发货通知；物流状态不能退回；发货状态快照修订；装箱增量乱序；缺第 2 条时先存第 3 条；连续已应用位置 |
| shipment-address-snapshot | [默认地址与发货快照](shipment-address-snapshot.md) | 默认地址变更；发货地址快照；同单改址；旧版本消息；交接结果未知；改址成功但新消息没到；改址后待发单补扫；扫描当前地址版本 |
| shipment-order-line-allocation | [商城拆包与原订单行分配](shipment-order-line-allocation.md) | 订单表能否用发货表；商城拆包；同 SKU 不同价格；原订单行；分批发货余量；取消包裹释放原行；交运未知不要释放；商城拆包断线按原交运号查询；子母单只签一件；母单不代表整单到货；签收按包裹原行件数 |
| shipment-header-pagination | [发货单分页与运单明细](shipment-header-pagination.md) | 发货单分页；一单多运单；连表翻页少单；发货单运费重复；按运单筛单保留明细；奖品价值范围；发货历史单价；缺价不是零；总数和列表不一致；发货批查快照；READ COMMITTED 拆查；发货 XLSX 明细分块；subFetcher 一单明细过多；明细游标写完整文件 |
| shipment-export-filter | [发货导出筛选](shipment-export-filter.md) | 发货导出为空；非主播筛选；排除名单NULL；未知渠道；绑定异常与零行区分；MyBatis 注释占位符；空授权列表不放开；异步导出撤权；旧下载链接；重新授权不复活 |
| shipment-file-import | [发货 Excel 保留文本编号并导入](shipment-file-import.md) | 批量发货Excel；发货表漏掉末行；发货多文件整批登记；同名发货表一次上传；两仓发货表HTTP整批接收；发货上传重复字段被吞；发货分片超限清理；多份发货表上传断线查回执；多文件逆序重传；同批两份同名发货表；等量发货表错仓；发货分片缺失或重复；末份发货表失败整批回滚；分仓发货同批并发重传；发货批次同号换分仓；发货换批次号重复导入；同一运单跨批登记；末行撞旧运单整批回滚；旧发货账启用跨批限制；并发抢同一运单；同批多行一票运单；openpyxl只读范围过小；发货清单等量换单；核对运单重复次数；19位订单号带后缀；运单前导零；导入误把行号转Long；重复订单编号表头；同单两条发货行；发货导入冲突回滚；上传两份只导第一份；同名 multipart 文件；隐藏页误导入；AutoPOI 指定页签；回滚后文件仍保存；上传断线原回执；同一请求号换表；导入成功没回包；重新打开页面查导入结果；不重传 Excel 查回执；同号并发上传；重复点击导入同时到达 |

[组件目录](../components/README.md) · [仓库 Skill](../../skills/middleware-solutions/SKILL.md) · [维护记录](../maintenance-log.md)

若问题同时命中已付后全退和未付款关单，从 [支付状态对账](payment-notify-idempotency.md#closed-reconciliation) 开始，再看 [条件关单](order-unpaid-timeout.md)；不能只按状态名匹配到关单。支付宝 App 生成支付串但查不到交易时，同时看[签名和对账边界](payment-notify-idempotency.md#alipay-app-orderstring)与本地库存关单。

没有匹配时说明库内缺口，不用名字相似的方案代替。候选见 [待办](backlog.md)。

在仓库根运行 `python3 -B skills/middleware-solutions/scripts/check-catalog.py`，检查首页、索引和场景页里的本地文件链接，以及[问法夹具](../../skills/middleware-solutions/references/catalog-cases.json)是否指向对应例程。它不校验锚点、外部网站或页面里的实测表述，也不评测客户端生成回答。
