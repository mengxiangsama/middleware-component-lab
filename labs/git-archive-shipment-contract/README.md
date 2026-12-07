# Git archive：从已审核提交构建发货接口交付包

**解决什么问题？** 给合作仓库发运单 JSON Schema、说明和样例时，仓库还留有内部评审夹具。不能因发包而从开发历史删除夹具，也不能把夹具交给合作方。交付包必须恰好含三个约定文件，样例运单号保留 `000021`。

**怎么用？** 在根目录用 `.gitattributes` 对内部目录标记 `export-ignore`，提交规则后由流水线指定审核过的提交或标签运行 `git archive`。最后校验归档实际文件清单（做发布门禁），而不是仅凭仓库目录推断。

## 最小接入

1. 在仓库根目录的 `.gitattributes` 写入：

   ```gitattributes
   /contract/review export-ignore
   ```

2. 提交属性，再打发布标签。固定该标签的已审核 SHA，产物写到仓库外的发布工作区：

   ```sh
   output=$(mktemp -d)
   git archive --format=tar --prefix=partner-v1/ --output="$output/partner-v1.tar" partner-v1 -- contract/
   tar -tf "$output/partner-v1.tar"
   ```

3. 让交付门禁比较包内允许的文件及内容。已打过的旧标签仍用旧提交里的属性；不能靠修改当前工作树来更正历史标签。这里不使用改变属性来源的 `--worktree-attributes`。`export-ignore` 不是访问控制，不能防止仓库读者查看已跟踪的数据。

## 复现

依赖 Git（支持 `git init --initial-branch`）和 Python 3.9+，无第三方包。不访问网络，不操作当前 checkout 或已有标签。

```sh
python3 -B labs/git-archive-shipment-contract/verify.py
```

| 操作 | 实际读到的包内容 |
| --- | --- |
| 初始标签或只改未提交的属性，再归档 HEAD | 多一个内部文件，被拒 |
| 提交规则后归档新标签 | 三个约定文件的字节逐一吻合，样例仍是 `000021` |
| 此时重新归档原标签 | 仍包含内部文件，被拒；新标签内文件仍由 Git 跟踪 |

验证读取 tar 成员而不解包，临时 Git 仓库自动删除。只验证 Git 本地 tar 输出，不覆盖托管平台生成的下载包、签名或真正对外交付。参考 [git archive](https://git-scm.com/docs/git-archive) 和 [gitattributes](https://git-scm.com/docs/gitattributes#_export_ignore)。
