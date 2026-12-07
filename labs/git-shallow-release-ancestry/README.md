# Git 浅克隆：发布前判定候选是否继承已上线版本

**解决什么问题？** 发布门禁要拦住不包含已上线修订的候选。CI 用深度 1 检出后，即使单独拉了旧发布标签，仍可能缺少连接两个提交的中间历史。此时 `git merge-base --is-ancestor` 给出的非零结果不是可信的生产结论。

**怎么用？** 固定来源可信的已上线和候选 SHA。先保证参与判断的两条历史完整，再运行可解释退出码的祖先检查。仅有两个对象不代表能遍历两者之间的历史。

## 最小接入

1. 优先让发布门禁使用完整检出。若已有浅克隆，先查看 `git rev-parse --is-shallow-repository`。在候选源本身有完整历史且允许拉取时，用 `git fetch --unshallow origin` 补历史，并复查标记。
2. 若候选支持来自多个引用，在检查前也要让仓库拥有相应引用及必要历史；适用时用固定 SHA 防止读取到运行途中变化的分支。
3. 执行 `git merge-base --is-ancestor "$deployed_sha" "$candidate_sha"`。历史可用时 0 表示祖先，1 表示非祖先，其他非零表示命令错误。不能获取历史、查不到对象、或确认仍为浅历史时，应将门禁标为“无法判断”，不跳过检查、不自动推进发布。

## 复现

依赖 Git（支持 `git switch`）和 Python 3，不用网络。该脚本用临时目录及 `file://` 创建真实的浅克隆，不修改当前仓库：

```sh
python3 -B labs/git-shallow-release-ancestry/verify.py
```

| 状态 | 真实退出码 |
| --- | --- |
| 浅克隆甚至缺旧提交 | 128，不能判断 |
| 旧对象单独拉到了，仍缺中间历史 | 1，但补历史后显示它确实是祖先 |
| 完整历史，已上线修订 1 → 候选修订 3 | 0，通过 |
| 完整历史，候选不包含预览分支 | 1，拒绝 |

只验证本机 Git 和合成发布清单，不修改生产流水线或部署。参考 [git merge-base](https://git-scm.com/docs/git-merge-base) · [git fetch](https://git-scm.com/docs/git-fetch) · [Git shallow](https://git-scm.com/docs/shallow)。
