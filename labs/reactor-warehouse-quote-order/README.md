# Project Reactor 并发查询仓库报价并保留业务顺序

结算页按东仓、西仓、北仓的业务顺序展示报价。并行查询可以提早开始等待各仓的响应。Project Reactor 的 `flatMapSequential` 提前订阅多个内部流，仍按输入顺序输出结果。只关心哪个报价先完成时，可以用 `flatMap`。[Reactor Flux API](https://projectreactor.io/docs/core/release/api/reactor/core/publisher/Flux.html)

| 组件或操作 | 分工 |
| --- | --- |
| `Flux` | 承载按业务规则排好的候选仓库。 |
| `Mono` | 每次订阅后开始一次报价查询，随后给出一个结果。 |
| `flatMapSequential` | 在所设并发范围内提前订阅，并暂存晚序仓库先返回的报价。 |

## 怎么接入

1. 将已排序的仓库交给 `Flux.fromIterable`，报价客户端返回 `Mono<Quote>`。把开始查询的动作放在订阅发生之后，才能由操作符控制同时订阅的数量。
2. 用 `flatMapSequential(client::quote, 2)` 让前两个仓库先开始。后一个报价提前返回时，等前一个结果一起按输入顺序发给客户端。页面可以按完成顺序展示时，用 `flatMap(client::quote, 2)`。[Reactor 操作符选择](https://projectreactor.io/docs/core/release/reference/apdx-operatorChoice.html)
3. 验证时分别检查开始订阅和实际输出的顺序。本例用 `Sinks.One` 控制报价完成的次序，运行真实 Reactor 流；业务接入时将其替换成实际报价客户端。

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络。从仓库根目录运行。[测试代码](src/test/java/io/github/middlewarelab/quotes/WarehouseQuoteOrderTest.java)

```sh
./mvnw -B -ntp -f labs/reactor-warehouse-quote-order/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 Reactor 3.9.0 上实测两项测试。两种操作最初都只订阅 east 与 west。测试让 west 先完成，并记录北仓何时开始。

| 操作符 | west 先完成时 | 最终输出 |
| --- | --- | --- |
| `flatMap` | 立即发出 west 并开始 north。测试随后让 north 先于 east 完成 | west、north、east |
| `flatMapSequential` | 暂未输出，等待 east。east 完成后发出 east、west，再开始 north | east、west、north |
