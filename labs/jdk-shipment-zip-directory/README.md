# JDK 发货对账 ZIP：读到两个 CSV 不代表归档完整

**解决什么问题：** 对账下载在最后一段断线，东、西仓 CSV 都已传完，但 ZIP 尚没传到中央目录。流式扫描能读出两张看似正确的表；直接换掉上次的报表，下载方却打不开整份归档。

**怎么使用：** 收到的文件先写入和正式文件同目录的私有暂存文件，确认传输已结束。用 `ZipFile` 重新打开，遍历中央目录并对独立可信清单核对文件名、唯一性与内容，全部通过才原子换版。失败清暂存，不动旧报表。

## 最小接入

依赖 JDK 21，无外部库或服务。调用方向校验器交付本次文件以及预先确定的应交内容，不从收到的 ZIP 自己推导应交清单。示例用小 CSV 的原文字节代表独立清单，并限制读入量。实际项目可逐条解析核对、按文件限制解压量并与可信数据源对账，不把打开 `ZipFile` 当作完整验收。此例不解压到可共享的文件路径。

```bash
tmp=$(mktemp -d)
trap 'rmdir "$tmp"' EXIT
java labs/jdk-shipment-zip-directory/Verify.java "$tmp"
java -ea labs/jdk-shipment-zip-directory/Verify.java "$tmp"
```

在同一文件系统内发布，使用 `ATOMIC_MOVE`。不支持原子移动时不要退回先删旧文件再写。替换现存文件的行为需在目标文件系统确认；本例只验云端 Linux 夹具，不保证掉电持久性、多个发布者或跨主机发布。

## 怎么核对

- 截断归档用 `ZipInputStream` 仍能读两个业务 CSV；`ZipFile` 拒绝打开，并保留旧报表。
- 完整归档里多交文件，或东仓同名 CSV 的金额由 900 变成 800 分，两种都拒绝并保留旧报表。
- 正确归档原子换版，选中的东、西仓分别为 900、400 分。

参考：[JDK ZipInputStream](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/zip/ZipInputStream.html) · [OpenJDK ZipFile 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/zip/ZipFile.java)。
