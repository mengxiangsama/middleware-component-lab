# Git bundle：离线接收发货契约的完整基线和增量

**解决什么问题：**隔离环境拿不到 Git 远端，需要从可信交付方更新发货契约。增量包可以显示新版的分支名和提交号，却仍依赖接收端没有的前置提交。预期先安全装入基线，再导入增量到候选分支；审核通过之前旧契约不变。

**怎么使用：**交付端用 `git bundle create base.bundle refs/heads/release` 提供基线；后续用 `git bundle create delta.bundle <基线提交>..refs/heads/release` 提供增量。通过可信交付渠道另外传递已审批提交与契约文件摘要，不能把增量包自报的头当作审批结论。

1. 接收端在目标仓库执行 `git bundle verify <包>`。如果提示缺前置，从可信的完整基线或缺失增量补齐，再验证；不要把 `list-heads` 当成完整性门禁。
2. 验证成功后，将增量通过 `git fetch --no-tags delta.bundle refs/heads/release:refs/heads/incoming` 提取到候选分支。核对候选提交、旧提交是祖先、契约文件摘要以及继续发布所需的业务检查，再从 release 使用 `git merge --ff-only incoming`。
3. 准备 Git 2.56 和 sha256sum；从仓库根运行 `sh labs/git-bundle-shipment-contract/verify.sh`。空仓可列增量头但拒绝导入；基线的契约为修订 1，只要求单号；验过增量与独立摘要后快进到修订 2，明确要求仓库字段。

Debian 13 / Git 2.56.1，只创建两个临时仓库和本地 bundle，不走网络，不测试签名、不接受第三方包、不涵盖大文件外部对象与真实部署。包结构、祖先和摘要核对都不能代替可信发布渠道；脚本中的两个输入来自同一个合成发布端，演示不同证据的核对顺序。

[Git bundle 官方手册](https://git-scm.com/docs/git-bundle) · [Git 上游前置对象测试](https://github.com/git/git/blob/v2.56.1/t/t6020-bundle-misc.sh)
