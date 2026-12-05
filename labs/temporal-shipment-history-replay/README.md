# Temporal Java：发布新流程前先回放旧发货历史

## 解决什么问题，怎么使用

发货流程旧版先等待，再返回可以处理。新版想在等待前增加一次登记 Activity。跨发布窗口的旧执行记录里，第一个业务命令仍是定时器；直接改命令顺序，旧执行回放时会发生不确定性错误。用 Temporal Java 的 `WorkflowReplayer` 检查同一份旧历史，并用 `Workflow.getVersion` 保留旧路径，给新的执行使用新路径。

准备 JDK 21 和可下载 Maven 依赖的网络。在仓库根目录运行：

```sh
sh labs/temporal-shipment-history-replay/verify.sh
```

脚本用仓库 Maven Wrapper、独立依赖目录与构建输出跑测试。Temporal Java SDK 1.41.1 自带的测试服务、真实 Worker 和内存历史参与验证，不需要 Docker 或线上集群。如果 Maven Central 必须经代理，请用当前环境的可用代理设置（例如通过 MAVEN_ARGS 指定 settings.xml）；示例不保存代理地址或凭据。

## 在哪里接入

1. 先用旧实现完成合成运单，取得真实执行历史。回放用 `WorkflowReplayer.replayWorkflowExecution(history, Implementation.class)`，它比较程序重新执行的命令与历史，不能替代真正接生产依赖时的端到端验证。
2. 新流程改变命令次序时，用稳定的变更 ID。此例 `getVersion("add-dispatch-audit-v1", Workflow.DEFAULT_VERSION, 1)`：默认分支不生成新增 Activity，版本 1 才先安排登记。不要在正常发布时随意删掉历史仍要走到的旧分支；团队需按在途执行与历史保留策略计划迁移。
3. 发布前至少验证三点：旧实现能回放旧历史；预期坏的未保护新版确实报告不确定性；加版本保护后旧历史通过，新执行的 Activity 也真的运行一次，随后新版历史可回放。
4. Activity 事务和幂等另行设计。示例只对合成运单登记，未调用仓库系统；回放比的是命令，不会重新执行既已记入历史的外部 Activity。

## 如何核对

| 运行路径 | 结果 |
| --- | --- |
| 旧实现回放旧历史 | 通过 |
| 未保护的新实现直接回放 | 实际不确定性异常：Activity 命令与旧定时器不匹配 |
| 版本化实现回放旧历史 | 保留原命令路径，回放通过 |
| 新工作流 | 执行登记 1 次，生成的新历史也可回放 |

测试中预期的负对照会在日志里留下不确定性提示，最终 Maven 应通过。验证只涵盖本机 SDK 与其测试服务，不验证生产 Server 或 Worker 的滚动部署。

[Temporal Java 版本化](https://docs.temporal.io/develop/java/versioning) · [Temporal Java 测试套件](https://docs.temporal.io/develop/java/testing-suite) · [SDK 1.41.1 WorkflowReplayer](https://github.com/temporalio/sdk-java/blob/v1.41.1/temporal-testing/src/main/java/io/temporal/testing/WorkflowReplayer.java)
