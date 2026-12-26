# 仓库扫码回执怎么拦住错误单号和时间？

**解决什么问题？** 扫码枪把换行写进单号或时间，或一条 JSON 中出现两个不同的扫码时间。旧入口会接收尾换行，普通解码还可能只留下最后一次赋值，造成对账串票或跨日。

**建议怎么使用？** 对约定六位数字文本单号、带时区时间的来源，在 HTTP 接收层拿到原始 JSON 文本后调用 [admit_json](../../labs/jsonschema-shipment-timestamp/verify.py)。保留前导零，重复字段即拒绝整条。只有上游已经检查过重复键时才直接给 admit 传对象。已覆盖的字段无法从字典恢复。

1. 启动时检查[契约](../../labs/jsonschema-shipment-timestamp/scan.schema.json)和缺时区反例。缺少实际时间检查能力则停止接收。Python 解码器查同名字段，jsonschema 检查字段集合、类型和格式，rfc3339-validator 检查日历和偏移。
2. 从仓库根按[安装与实测](../../labs/jsonschema-shipment-timestamp/README.md#raw-scan)准备环境，运行 `python3 -B labs/jsonschema-shipment-timestamp/verify.py`。错误输入后列表应为空，修正后只有 000021 一条。字段内换行和 JSON 文档末尾换行分别处理。
3. 坏回执交来源更正，不把缺失时区猜成本地时间。校验通过也要另查业务时间范围。并发重投需使用来源和事件号去重，单号不能区分多次扫描。需要持久发布时参考[业务行与待发事件同事务](shipment-outbox-event.md)。

2026-12-27，Python 3.13.7、jsonschema 4.26.0、rfc3339-validator 0.1.4。验证到进程内列表，未接扫码设备、数据库或消息队列。批量文件交付另查[发货文件导入](shipment-file-import.md)。
