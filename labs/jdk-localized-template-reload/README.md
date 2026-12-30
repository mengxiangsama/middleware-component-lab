# 活动金额提示模板：校验通过再热更新

**解决什么问题？** 活动文案改完后，印尼语提示出现 `{}`，漏掉“还差多少”，或者金额被按服务器的英文习惯显示。配置能被 Java 读成 Properties，不代表它能正确渲染。

**怎么用？** 先区分坏模板和坏金额。模板缺参就拒绝整包，只有某个请求的金额不能精确展示时，[仅隐藏这次提示](#request-amount)。时间缺失时见[活动起止参数检查](#request-window)。

配置监听回调收到一组文本，先用 Reader 解析，按请求语言和约定的字段做试渲染，两条文案全过才替换该语言的不可变快照。请求取一次快照，并创建独立的 `MessageFormat(pattern, locale)`，不要共享可变格式化器。坏版本记录配置标识和拒绝原因、仍用上一版；冷启动没有旧版时用经过同样验证的内置模板，或暂停展示。金额和时间沿用业务计算结果，不由文案反推。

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

<a id="request-amount"></a>

## 还差 0.004，为什么页面显示 0,00？

**问题**　模板通过了试渲染，真正请求的金额却可能需要更多小数位。固定两位的格式会把 `0.004` 和真零都显示成 `0,00`，也会把 `0.006` 显示成 `0,01`。用户无法知道达标还差多少。

**建议**　适用于业务约定门槛和剩余金额必须精确到两位的活动。业务层按自己的规则计算两项 `BigDecimal`，页面组装处调用 [`Templates.render`](Verify.java)。有可用模板时，任一金额缺失或去掉尾零后仍超过两位，方法就返回空映射。调用方应同时清除横幅和详情，记录异常并向业务层重新取值。不要拿之前的文案填充，也不要用显示值判定达标或发奖。

- `fitsDisplay` 接受真零和 `12.340`，直接按小数位数大于二拒绝会误伤尾零。重复请求得到同样的空结果，不写模板、不改活动进度。以一次请求读取的同一份快照生成两段提示。
- 修正输入后直接重试，模板无须重新发布。如果源数据已被舍入，展示层无法还原。活动允许三位小数时应另定格式、参数契约和验收样本。若合同约定先按指定规则取整，须由业务层统一执行。例程不验证币种、金额上下界或达标计算。

从仓库根运行 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`。2026-12-16，macOS 26.5 arm64，OpenJDK 17.0.16 和 21.0.5 分别实测。前两行左侧为直接格式化对照，右侧为实际返回条数。随后同一模板对精确金额恢复两条提示。

```text
raw 0.004 -> Dari 09:00 hingga 18:00; minimum 1.234,50; sisa 0,00 | guarded notices=0
raw 0.006 -> Dari 09:00 hingga 18:00; minimum 1.234,50; sisa 0,01 | guarded notices=0
PASS same templates, both notices: Dari 09:00 hingga 18:00; minimum 12,34; sisa 0,01
```

还断言了门槛 `100.001`、任一金额缺失、真零、重复调用、八种坏包保留上版和合法重排。这里只测 Java 请求输出，未渲染实际客户端页面。

[业务选型](../../docs/scenarios/localized-promotion-template.md#request-amount) · [MessageFormat 子格式](https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/text/MessageFormat.html) · [DecimalFormat 舍入](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/DecimalFormat.html) · [BigDecimal 去尾零](https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/math/BigDecimal.html#stripTrailingZeros%28%29)

<a id="request-window"></a>

## 活动时间在模板里，为什么实际提示写着 hingga null？

**解决什么业务问题？** 活动门槛、剩余金额和语言包都正确，但某次请求没有结束时间。直接格式化会显示 `hingga null`。开始时间只有不换行空格时，单用 `String.isBlank()` 也会漏掉。用户无法据此判断活动何时有效。

**建议怎么使用？** 仅在两个时间都必填的活动使用。业务层先按活动时区和语言生成可信的起止文本，缺值保留 Java 的 null，不要提前转成字符串。组装页面时调用 [Verify.java](Verify.java) 的 `Templates.render`。配置审核处理坏模板，逐次请求检查处理空值，两者分开。

1. 已有有效快照时，整个通知对象缺失或任一时间仅由空白、空格字符和 Unicode 格式控制符组成，返回空映射。内部窄空格不删除。金额另按[原精度规则](#request-amount)校验。
2. 调用方应把返回值整体替换到当前页面，空映射清掉两处，不能合并到上一单的旧文案。异步页面还需核对请求归属以免旧结果覆盖。重试无需修改共享模板，修复输入后使用那次调用取到的已验快照。
3. 这里只检查文本是否缺失，不解析日期、不验证先后或活动资格，也不会识别已转为普通字符串的 `"null"`。长期有效等没有截止的活动需要不同模板契约。没有任何已验配置时仍按原冷启动策略处理。

仓库根执行，无额外依赖。

```sh
java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java
```

2026-12-23，macOS 26.5 arm64，OpenJDK 17.0.16、21.0.5。修复前同一测试在缺起点时失败。修复后普通与重排模板各输出以下一行。

```text
CHECK raw_end=null incomplete=14 notices=0 retry=0 recovered=2
```

每种顺序均验起止两端分别缺值、空串、空白、不换行空格、窄不换行空格、零宽空格和混合方向标记。缺失请求重试仍为空，下一次有效请求两处恢复。含窄空格的上午和下午文本及真实零金额保留。原金额、八类坏包和重排断言通过。未验证真实页面、配置中心或并发响应顺序。

[MessageFormat](https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/text/MessageFormat.html) · [OpenJDK 实现](https://raw.githubusercontent.com/openjdk/jdk21u/master/src/java.base/share/classes/java/text/MessageFormat.java) · [空白字符](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Character.html) · [官方示例](https://docs.oracle.com/javase/tutorial/i18n/format/messageFormat.html)

<a id="view-clear"></a>
## 活动提示返回空结果后，怎么避免旧金额重新出现？

**解决什么业务问题？** 服务已经隐藏无法精确显示的金额，客户端仍可能保留先前的文本，或被较慢的回调覆盖。验收时同时核对横幅、详情的文本和可见属性，确认真实零金额仍能恢复。

**建议怎么使用？** 一个页面持有一个 [View](VerifyView.java)，两个 JLabel 由同一事件线程更新。适用于可以在请求期间隐藏旧内容的 Swing 页面。每次重试创建新标记，不能只比较活动编号，同一活动的余额也会变。

1. 在事件线程调用 `Object token = view.begin()` 清空并隐藏两处。后台取得 [Templates.render](Verify.java) 的不可变映射后调用 `view.complete(token, result)`。失败或取消时传空映射。
2. 回调进入事件队列后再比较标记，首次匹配即使结果为空也消耗标记。旧成功、旧失败和重复回调均不会改变当前显示。字段缺失时整对隐藏。换号、卸载或取消后不再等待时在事件线程调用 `view.reset()`。
3. 数据修复后发新请求。取消后台工作可减少开销，已经入队的回调仍须校验。这里没有业务写入，无需补偿交易。

只需要带 java.desktop 的完整 JDK。从仓库根运行，编译产物写入独立临时目录。

```sh
(
  set -eu
  out=$(mktemp -d)
  trap 'rm -rf -- "$out"' EXIT
  src=labs/jdk-localized-template-reload
  javac -J-Djava.awt.headless=true -encoding UTF-8 -d "$out" "$src/Verify.java" "$src/VerifyView.java"
  java -Djava.awt.headless=true -Dfile.encoding=UTF-8 -cp "$out" Verify
  java -Djava.awt.headless=true -Dfile.encoding=UTF-8 -cp "$out" VerifyView
)
```

2026-12-30，macOS 26.5 arm64，Microsoft OpenJDK 17.0.16 和 Corretto 21.0.5。原模板回归通过，两版控件验证均输出：

```text
0.004 then late and duplicate callbacks: both empty and hidden
zero then stale error: both visible, remaining=0,00
partial pair and detached page: both empty and hidden
```

测试按指定顺序提交回调，在真实 Swing 事件线程读取控件状态。没有打开窗口或验证屏幕绘制、网络时序、浏览器、移动端及 Nacos 联调。参考 [事件派发线程](https://docs.oracle.com/javase/tutorial/uiswing/concurrency/dispatch.html)与 [JLabel](https://docs.oracle.com/en/java/javase/17/docs/api/java.desktop/javax/swing/JLabel.html)。
