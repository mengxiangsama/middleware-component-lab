# Apache Commons Configuration + Java 发货参数按仓区覆盖

## 项目中解决什么问题

发货 Worker 在多个仓区运行，共用一份默认批量大小、轮询超时和报表路径模板。西仓想调整批量和目录。如果每个仓区复制完整配置，默认值变化后容易漏改。Commons Configuration 让 Worker 按固定顺序读取两份文件，仓区只写需要覆盖的键。

## 怎么一起用

1. Maven 引入 `org.apache.commons:commons-configuration2:2.15.1`。用 `PropertiesConfiguration` 读取 UTF-8 本地文件。将仓区文件先加入 `CompositeConfiguration`，默认文件后加入。同名键使用先加入配置里的值，缺失键继续向后查找。 [配置覆盖顺序](https://commons.apache.org/proper/commons-configuration/userguide/howto_compositeconfiguration.html)
2. 在默认文件写入共享值与报表路径模板。配置组合后，模板变量从组合配置中取值。

   ```properties
   warehouse.code=east
   dispatch.max-batch-size=50
   dispatch.poll-timeout-seconds=12
   reports.root=/local/warehouse-reports
   reports.path=${reports.root}/${warehouse.code}
   ```

   西仓文件只写以下覆盖项。

   ```properties
   warehouse.code=west
   dispatch.max-batch-size=80
   reports.root=/warehouse/reports
   ```

3. Worker 启动时调用 `DispatchSettings.load(defaults, warehouseOverrides)`。通过 `getInt` 读取批量和超时，用 `getString` 读取展开后的报表路径，再将值交给发货 Worker。数值转换失败会抛出包含配置项名称的异常，可在启动时定位配置错误。 [读取代码](src/main/java/io/github/middlewarelab/warehouseconfig/DispatchSettings.java)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/commons-configuration-warehouse-overrides/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、Commons Configuration 2.15.1 实测两项通过。测试在临时目录创建实际 `.properties` 文件。

| 文件组合 | 实测结果 |
| --- | --- |
| 西仓覆盖成功 | 批量 80、默认超时 12 秒、路径 `/warehouse/reports/west` |
| 东仓覆盖文件为空 | 批量 50、超时 12 秒、路径 `/local/warehouse-reports/east` |
| 西仓批量写成 `eighty` | 对 `dispatch.max-batch-size` 抛出 `ConversionException` |

参阅 [Commons Configuration 2.15.1 发布说明](https://commons.apache.org/proper/commons-configuration/changes.html#a2.15.1) 和 [配置变量展开](https://commons.apache.org/proper/commons-configuration/userguide/howto_basicfeatures.html#Variable_Interpolation)。
