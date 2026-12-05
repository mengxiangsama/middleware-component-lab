# Commons Configuration：拒绝坏配置，正在发货的批次不换规则

## 解决什么问题，怎么使用

发货 Worker 增大发货批量时，还要看允许重试次数。批量 4、重试 2 各自合法，但一次批次最多尝试 12 次，超过本例上限 8。如果热更新逐字段替换，Worker 可能得到异常组合，正在跑的批次也可能半途切换。用 Commons Configuration 发现文件变动并读取候选；应用把完整、合法的候选一次替换成新的配置快照。

需要 JDK 21、curl 和 Maven Central 网络。在仓库根目录执行：

```sh
sh labs/commons-configuration-dispatch-reload/verify.sh
```

脚本在临时目录下载 Commons Configuration 2.15.1 及样例所需依赖，读写真实 properties 文件；无需 Maven、Docker。

## 在哪里接入

1. 以 `org.apache.commons:commons-configuration2:2.15.1` 创建 `ReloadingFileBasedConfigurationBuilder<PropertiesConfiguration>`，设置配置文件和 UTF-8。启动时读取并验证，失败就不要启动 Worker。最小输入：

   ```properties
   dispatch.max-batch=2
   dispatch.retries=1
   ```

2. 配置发布者先在同目录写完整文件，再原子替换。Worker 用单一调度入口周期调用 `getReloadingController().checkForReloading(null)`；探测到文件变化后再次 `getConfiguration()` 获取候选。例子用明确递增的文件 mtime 与手动触发去掉等待；生产要考虑扫描周期、文件系统 mtime 粒度和部署方式。
3. 对候选不仅检查每个字段，还检查总预算 `批次大小 × (1 + 重试次数) ≤ 8`。校验失败保留上一次有效值并记录可定位的原因；成功将不可变的 `Settings` 一次替换。不要让发货线程通过 builder 的临时配置读多次字段。
4. 每个批次入口取一次快照，重试也用该快照。新批次使用新值。多副本如何安排一致的版本切换需要额外协议，此例只处理一个 Worker。

## 如何核对

| 文件变化 | 5 单业务结果 |
| --- | --- |
| 启动用批量 2、重试 1 | 规划 2、2、1 |
| 改成批量 4、重试 2 | 两字段单独合法但总预算 12，拒绝且仍是 2、2、1 |
| 改成批量 3、重试 1 | 新批次规划 3、2；旧批次的快照仍为 2、2、1 |

验证包含文件未变不换快照、坏版本后的恢复和已捕获快照的行为；使用真实库及文件替换，不验证并行调度压力、远程配置中心或实际发货。

[Commons Configuration 重载官方示例](https://commons.apache.org/proper/commons-configuration/userguide/howto_reloading.html) · [Apache Commons Configuration 官方源码](https://github.com/apache/commons-configuration)
