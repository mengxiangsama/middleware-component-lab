# 活动金额提示模板：校验通过再热更新

**解决什么问题？** 活动文案改完后，印尼语提示出现 `{}`，漏掉“还差多少”，或者金额被按服务器的英文习惯显示。配置能被 Java 读成 Properties，不代表它能正确渲染。

**怎么用？** 配置监听回调收到一组文本，先用 Reader 解析，按请求语言和约定的字段做试渲染，两条文案全过才替换该语言的不可变快照。请求取一次快照，并创建独立的 `MessageFormat(pattern, locale)`，不要共享可变格式化器。坏版本记录配置标识和拒绝原因、仍用上一版；冷启动没有旧版时用经过同样验证的内置模板，或暂停展示。金额和时间沿用业务计算结果，不由文案反推。

| 参数 | 类型和含义 |
| --- | --- |
| `{0}`、`{1}` | 业务时区已处理好的起止时间文本 |
| `{2,number,#,##0.00}`、`{3,number,#,##0.00}` | 最低门槛和剩余金额，传 BigDecimal，币种由业务决定 |

例程限定四个参数各出现一次、没有可见花括号，金额采用固定两位小数格式，文案可重排参数。校验实际渲染的参数区间，不把引号内的字面量当槽位；限定使用约定的格式，不支持任意 MessageFormat（尤其不支持 choice 或富文本）。发布更新建议按语言串行，或对可比较的来源版本做防倒退；独立校验器不负责通知排序。相同正文可重放，生产端可按来源版本抑制重复告警。真实翻译仍要人工核对“门槛”“剩余”语义和语序，程序不能判断译文含义。

独立校验只需要 JDK 17 或 21。从仓库根运行下列命令。

```sh
java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java
```

2026-12-14，OpenAI 托管 Debian 13 x86_64，OpenJDK 21.0.13.1。[代码和断言](Verify.java)验证：默认 US 显示 `1,234.50 / 12.34`；显式 id-ID 显示 `1.234,50 / 12,34`；空花括号、少参、引号里的假槽位、重复错参、额外索引或缺键均不替换旧版；合法重排后才展示新行。新输入 `2000 / 0` 重新渲染为 `2.000,00 / 0,00`，不把测试值存进运行时。

2026-12-14 在 macOS 26.5 arm64 上用 OpenJDK 17.0.16、21.0.5 各复跑一次。新增重复详情键和多余字段两个对照，八类坏包都保留旧版，合法重排生效。独立命令不启动 Nacos。另见[真实 Nacos 订阅、修复和旧版重发](../nacos-order-config/README.md#promotion-listener)。[JDK 21 MessageFormat](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/MessageFormat.html) · [Nacos Java SDK](https://nacos.io/en/docs/latest/manual/user/java-sdk/usage/)
