# OpenTofu 用 moved 重命名仓库对账资源

## 在项目中解决什么问题

运维代码重构时，仓库对账资源的 Terraform 地址可能需要改名。配置名称改了以后，OpenTofu 需要知道新地址接管旧状态条目，否则计划可能把原地址视为待删除、把新地址视为待创建。通过声明 `moved`，可以把地址迁移和业务变更一起纳入代码评审。

## 怎么接入

1. 在同一配置或模块中把资源改到目标地址。本例把 [原地址](fixtures/before/main.tf) `terraform_data.warehouse_job` 改为 [新地址](fixtures/after/main.tf) `terraform_data.warehouse_reconciliation`，输入仍指向东仓发货对账任务。
2. 加入 [moved 块](fixtures/after/moved.tf)，`from` 和 `to` 分别写旧地址和新地址。运行 `tofu plan`，核对它报告旧地址的资源移动到新地址，再检查没有意外的新增、删除或修改。
3. 应用检查通过的计划后，用 `tofu show` 或 `tofu state list` 核对新地址。保留声明式迁移，可以让尚未迁移的其他环境更新同一条状态记录。[OpenTofu 模块重构](https://opentofu.org/docs/language/modules/develop/refactoring/)

## 运行与验证

安装 OpenTofu 并把 `tofu` 放在 PATH，使用 Python 3.10+ 从仓库根目录执行。

```bash
python3 -B labs/opentofu-warehouse-resource-move/verify.py
```

[验证程序](verify.py)在临时目录创建内置的 `terraform_data` 资源和本地状态。实验无需云端账号或第三方 Provider，退出时回收临时状态、配置和计划文件。

| 操作 | OpenTofu 1.13.11 实测 |
| --- | --- |
| 创建初始本地资源 | 状态地址为 `terraform_data.warehouse_job` |
| 只改名称，查看计划 | 计划包含一次删除和一次创建。该计划只查看 |
| 加入 moved，查看计划 | 行为为 `no-op`，计划 JSON 中记录 `previous_address` |
| 应用带 moved 的计划 | 状态地址变为 `terraform_data.warehouse_reconciliation`，原资源的 ID 和输入保持一致 |

[OpenTofu terraform_data](https://opentofu.org/docs/language/resources/tf-data/) · [计划 JSON](https://opentofu.org/docs/internals/json-format/) · [OpenTofu 1.13.11](https://github.com/opentofu/opentofu/releases/tag/v1.13.11)
