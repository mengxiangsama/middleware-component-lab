# 制单前，仓库名截短后怎样让打单员区分两个仓？

**解决什么业务问题？** 接口限制标题 UTF-8 字节数。上海中心仓东和上海中心仓西都能截成合法文本，却成了同一行字。还要防止把组合 emoji 或重音字切开。

**建议怎么使用？** 如果面单允许显示稳定仓码，先为仓码预留固定字节，再截取仓名的完整字素。承运请求仍单独传真实仓库 ID。已经签发的面单出现半张、错票或换版，转[下载与入队](shipment-label-download.md)，不要修改已签发正文。

| 场景 | 选法 | 证据边界 |
| --- | --- | --- |
| 同一前缀的仓必须可分 | [仓码加仓名](../../labs/icu4j-shipment-label-byte-limit/WarehouseTitle.java)牺牲七字节，要求仓码唯一且允许展示 | [双仓与失败恢复](../../labs/icu4j-shipment-label-byte-limit/VerifyTitle.java)，2026-12-24，OpenJDK 25、ICU4J 79.1 |
| 已有独立仓码栏，名称只作说明 | [只按字素截短](../../labs/icu4j-shipment-label-byte-limit/LabelPrefix.java)，能保留更多字，但可能同名 | 同日同环境复验中文、组合 emoji、重音与损坏输入 |
| 不想增加依赖 | [JDK 自带边界对照](../../labs/icu4j-shipment-label-byte-limit/CompareJdk21.java)，先验实际字体语言语料和运行时 | 同日 OpenJDK 25 复跑边界样例，未替换仓码方案中的 ICU4J |

在生成承运请求前，读取同一版本的仓库目录，每仓一项。调用 `WarehouseTitle.prepare(directory, 16)` 后按仓码取标题。目录有重复码或首个完整字素放不下时整批停止，修正目录或审批短名后重试。不要截仓码、临时拼序号或由标题反推发货仓。

从仓库根按[依赖、命令和实测](../../labs/icu4j-shipment-label-byte-limit/README.md#warehouse-code)准备 JAR，运行 `java --class-path "$jar" labs/icu4j-shipment-label-byte-limit/VerifyTitle.java`。两仓各占 16 字节，倒序重跑仍按原码区分。只验字段生成，未验证承运商接收、打印宽度或设备出纸。

<a id="name-content"></a>
## 仓名明明不空，制单截短后怎么只剩仓码？

如果必须保留部分仓名，在[目录生成](../../labs/icu4j-shipment-label-byte-limit/WarehouseTitle.java)时只检查字节截短后的名称部分。原名有“东仓”、成品有仓码，都不能说明中间保留了有效仓名。样例要求至少一个符合规则的字母、数字或图形字符。只有占位符时拒绝整批，换获批短名再生成。若业务允许仅展示仓码，应另按该模板契约处理。

2026-12-26，OpenJDK 25、ICU4J 79.1，实测 10 字节预算下拦住零宽空格等占位前缀，换名后得到 `[B001] 东`。未验证渠道和打印效果。[复现命令与边界](../../labs/icu4j-shipment-label-byte-limit/README.md#name-content) · [断言](../../labs/icu4j-shipment-label-byte-limit/VerifyTitle.java)
