# CEL Java 用商家规则选择当日快送

发货服务需要按商家的配置决定是否给订单使用当日快送。运营可以调整支持的仓库、箱数和重量限制。CEL Java 将配置中的表达式解析并检查，发货服务把每张单的业务字段交给已经编译好的规则，按布尔结果选择承运方案。

## 怎样接入

1. 引入 `dev.cel:compiler:0.15.0` 和 `dev.cel:runtime:0.15.0`。应用声明仓库为字符串，箱数和克重为整数，商家快送开关为布尔值，并把规则的结果类型设为布尔。
2. 在商家规则发布时，调用 [ShipmentRoutingRule.compile](src/main/java/io/github/middlewarelab/cel/ShipmentRoutingRule.java) 完成语法解析、类型检查和执行计划创建。类型错误会提供诊断信息，只有成功编译的规则才可用于发货。
3. 发货时用对应商家的规则对象调用 `route(shipment)`。每单绑定自己的字段，重复使用已编译程序。规则为真时选择当日快送，其余正常发货单选择标准配送。

```cel
merchantExpressEnabled && warehouse == 'EAST' && cartons <= 4 && weightGrams <= 12000
```

这个规则在订单服务 JVM 内根据发货单数据做业务决策。仓库访问授权和部署参数结构校验分别见 [OPA 运单授权](../opa-shipment-authorization/README.md) 和 [CUE 部署预算](../cue-database-budget/README.md)。

## 运行验证

使用 JDK 17 在仓库根目录运行。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/cel-java-shipment-routing/pom.xml clean test
```

| 输入 | 实测结果 |
| --- | --- |
| 商家开通快送，东仓，4 箱，12000 克 | 当日快送 |
| 换成西仓、增加到 5 箱、增加到 12001 克，或关闭商家快送开关 | 分别得到标准配送 |
| 规则把 `cartons` 与字符串 `'4'` 比较 | 编译失败，诊断显示这两个操作数没有匹配的比较形式 |
| 规则直接返回 `warehouse` 字符串 | 编译失败，诊断显示规则必须返回布尔值 |

## 官方资料

- [CEL Java 0.15.0 源码](https://github.com/cel-expr/cel-java/tree/v0.15.0) · [CEL 编译与求值流程](https://cel.dev/overview/cel-overview)
