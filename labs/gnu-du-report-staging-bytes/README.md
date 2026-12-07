# GNU du：清理导出工作区前，分清文件长度与实际占用

**解决什么问题：** 发货报表的中间快照可能是稀疏文件，显示为 8 MiB 却只占很少磁盘块；另一份字节完全相同的拷贝可能实际分配 8 MiB。重试留下两个路径也不一定是两份数据，有时只是同一文件的硬链接。按文件长度叠加会错估可清理空间。

**怎么使用：** GNU `du -B1` 看文件系统报告的已分配字节，`du -B1 --apparent-size` 看逻辑长度。对一组路径运行同一次 `du -cB1` 来累计而不重复计数硬链接；用 `stat -c '%d %i %h'` 对比设备、inode 和链接数。只有本轮拥有、没有留存或仍用引用的路径才能删，不能把删除一个名字当实际释放全部数据。

```sh
sh labs/gnu-du-report-staging-bytes/verify.sh
```

依赖 Linux/GNU coreutils 和 shell。脚本在独立目录建一个稀疏报表及内容完全相同的写实拷贝，再创建并移除一个自有链接。两份逻辑长度同为 8,388,608；测试文件系统分配 4,096 与 8,388,608 字节。两条硬链接默认总占用 8,388,608，`-l` 强制重复计数变 16,777,216；删去一个名字后另一条仍保留原数据和占用。配额、压缩/写时复制文件系统、打开的文件句柄和总体盘余量不在实测范围，不能用该数值估算云存储账单。

[GNU du 手册](https://www.gnu.org/software/coreutils/du) · [GNU cp 手册](https://www.gnu.org/software/coreutils/cp) · [coreutils 9.7 文档源](https://github.com/coreutils/coreutils/blob/v9.7/doc/coreutils.texi)
