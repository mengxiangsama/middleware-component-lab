# Jayway JsonPath：通配提取的运费不能按位置贴回原运单

## 这个组件在项目中解决什么问题

对账批处理从 JSON 读运单号和分单位运费。用两条通配表达式分别抽取 ID 和金额，某单缺字段时，默认金额结果可能少一个元素。按位置配对会把第三单的未知值和第四单的零元贴错，最后一单也不见了。正确结果必须保留运单身份，分别表示没有字段、已上报但未知、实收是零。

## 怎么使用

1. Java 在已有项目加入 `com.jayway.jsonpath:json-path:2.10.0`。对于一行一个对账对象，先提取 `$.shipments[*]`，然后在每一行读取 ID 与费用，校验 ID、整数类型和必要字段，再按真实 ID 生成结果。
2. 用 `containsKey("fee_cents")` 判断缺字段。若业务要求字段都存在，可用 `Option.REQUIRE_PROPERTIES` 做通配路径的缺字段检查，但它不保证非空、数据类型或身份唯一。 `DEFAULT_PATH_LEAF_TO_NULL` 只适合「缺少」与「显式 null」同义的契约，不可在本例中把它们合并。不要同时将路径失败全吞掉。
3. 复核输出中的 ID 与金额是否同源，发现缺字段则隔离对应运单，而不是用 0 替代。本例只接受可用 Java Integer 表示的非负分值，大额生产系统需按已定上界选类型。

```sh
# JDK 21、curl，可访问 Maven Central；只下载到本轮临时目录。
sh labs/jsonpath-shipment-fee-alignment/verify.sh
```

Debian 13 x86_64 / JDK 21.0.13.1 / JsonPath 2.10.0 + json-smart 2.6.0 实跑：[Verify.java](Verify.java) 的 4 行来源，默认运费列表只有 `[1190, null, 0]`；填充模式得 `[1190, null, null, 0]`；必需字段模式拒绝缺值路径。整行处理保持带前导零的 ID，`000043` 进缺失列表，`000044=null` 保持未知，`000045=0` 保持零元。内存合成数据，未连接支付或仓库。所有 JAR 仅在独立临时目录中，退出时删除。

[JsonPath 官方 README](https://github.com/json-path/JsonPath/blob/json-path-2.10.0/README.md) · [2.10.0 Option API](https://www.javadoc.io/static/com.jayway.jsonpath/json-path/2.10.0/com/jayway/jsonpath/Option.html)
