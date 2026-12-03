# Picocli + Java 验证发货对账命令的仓区范围

## 项目中解决什么问题

运营人员手工准备某日的发货对账，需要明确只选一个仓区，或确认覆盖全部仓区。命令可以在生成计划前验证范围和日期，这样脚本能根据退出码判断本次输入是否有效。本例的计划输出只包含业务日期和仓区列表。

## 怎么一起用

1. Maven 引入 `info.picocli:picocli:4.7.7`。用 `@Command` 定义命令，把 `--date` 声明为必填的 `LocalDate`，Picocli 会完成日期转换。 [命令实现](src/main/java/io/github/middlewarelab/shipmentcli/ShipmentPlanCommand.java)
2. 用 `@ArgGroup(exclusive = true, multiplicity = "1")` 声明两个互斥选项，要求在 `--warehouse EAST`、`--warehouse WEST` 和 `--all-warehouses` 中明确选择一种范围。 [参数组文档](https://picocli.info/apidocs/picocli/CommandLine.ArgGroup.html)
3. 通过 `new CommandLine(command).execute(args)` 启动命令。解析成功才执行 `call()`。示例把计划写到标准输出，参数错误写到标准错误，并在 `main` 透传进程退出码。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/picocli-shipment-reconciliation-scope/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、Picocli 4.7.7 实测五项通过。测试直接使用命令入口 `CommandLine.execute`，观察输出和退出码。

| 命令参数 | 实测结果 |
| --- | --- |
| `--date 2026-11-30 --warehouse EAST` | 退出码 0，输出 `date=2026-11-30 warehouses=EAST` |
| `--date 2026-11-30 --all-warehouses` | 退出码 0，输出 `date=2026-11-30 warehouses=EAST,WEST` |
| 只提交日期，或同时指定单仓和全仓 | 退出码 2，在标准错误提示缺少范围或选项互斥，计划输出为空 |
| `--date 2026-02-30 --warehouse EAST` | 退出码 2，在标准错误提示日期无效，计划输出为空 |
| `--help` | 退出码 0，输出用法 |

参阅 [Picocli 互斥选项指南](https://picocli.info/#_mutually_exclusive_options) 和 [4.7.7 发布说明](https://github.com/remkop/picocli/releases/tag/v4.7.7)。
