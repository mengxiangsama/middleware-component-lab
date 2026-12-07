# Git gitattributes：让发布脚本在跨平台检出后仍以 LF 运行

**解决什么问题：** Java 服务的发货导出脚本在仓库里是 LF，但某次 checkout 按环境配置变成 CRLF。如果把工作区直接打包到 Linux，执行 `./report.sh` 可能失败。只看提交里的源码会漏掉工作区字节差异。

**怎么使用：** 在仓库根的 `.gitattributes` 给需要保持 Unix 换行的入口明确规则，例如 `*.sh text eol=lf`。用 `git ls-files --eol report.sh` 同时查看索引和工作树，再在新的干净检出实跑。老文件若索引也不规范，先在干净分支上对明确路径重新归一化（例如 `git add --renormalize -- path/to/report.sh`），审查暂存差异；不需要全局关闭开发者自己的换行配置。

```sh
sh labs/git-shell-checkout-line-endings/verify.sh
```

依赖 Git、POSIX shell 和能执行临时文件的 Linux。脚本用同一提交文件在两个独立检出里比较：`core.autocrlf=true` 且无规则时为 `i/lf w/crlf`，直接启动失败；添加规则后仍然以相同的配置检出，工作树为 `i/lf w/lf`，脚本成功输出 `shipment_batch=7`，索引内容两次完全一致。只改演示的临时仓库，没有联网、修改当前工程的行尾或实测真实 Windows 主机；可执行权限也应单独核对。

[Git gitattributes](https://git-scm.com/docs/gitattributes) · [Git add --renormalize](https://git-scm.com/docs/git-add#Documentation/git-add.txt---renormalize) · [Git 上游换行测试](https://github.com/git/git/blob/master/t/t0027-auto-crlf.sh)
