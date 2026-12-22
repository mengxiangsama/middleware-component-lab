# ICU4J：仓库列表从拼音切到笔画，旧游标必须重开

**解决什么问题？** 第一页按拼音显示安庆仓和北京仓 1，下一页之前列表切到笔画排序。直接把旧游标的北京仓 1 当新顺序起点，会漏掉上海仓和广州仓，还会再看到安庆仓。同名仓加 ID 次序只能解决固定排序内的平局。

**怎么使用？** Java 使用 `com.ibm.icu:icu4j:79.1`；比较仓库名再比稳定仓库 ID。游标绑定服务端选定的排序规则、规则版本、目录版本和授权范围。下一页读取时先验元数据，再用该版的名与 ID 作为起点。版本不符就让列表从第一页重开，不尝试把旧边界换算成新边界。

1. 用 ICU4J 的 `Collator.getInstance(ULocale.forLanguageTag(...)).freeze()` 生成固定比较器。例程使用 `zh-Hans-u-co-pinyin` 与 `zh-Hans-u-co-stroke`。如果生产设置强度、忽略标点或定制规则，也要纳入规则版本；只记语言或只记 ICU 版本不够。若持久化排序键，应按同一规则生成和比较；数据库索引排序若不等价，不要混作同一个游标。
2. 在列表服务入口读取固定目录版。首屏由这个版本生成游标，续页对照 [最小 Java 实现](Verify.java)：排序规则、运行时规则版及目录都有版本边界，再比较最后一行的名称和 ID。例程游标是服务端内存对象；真实接口还应验证授权范围与查询条件，不信任客户端声明的目录或排序元数据。
3. 不能续查时整个列表重开，客户端替换旧列表，不把新第一页追加在旧页后。若业务必须继续旧页，可保留旧目录与相同的排序实现或整版有序快照，直到游标过期；额外保留成本更高，本轮未验证该替代方案。

[ICU 排序规则](https://unicode-org.github.io/icu/userguide/collation/) · [ICU 排序架构和排序键](https://unicode-org.github.io/icu/userguide/collation/architecture.html) · [79.1 发行版](https://github.com/unicode-org/icu/releases/tag/release-79.1)

## 运行与核对

需 JDK 21、curl、sha256sum。仓库根运行：

```sh
sh labs/icu4j-warehouse-cursor-revision/verify.sh
```

2026-12-22 云端 Debian 13 x86_64、JDK 21、ICU4J 79.1，六条合成仓库。两条北京仓同名但编号不同。

| 操作 | 仓库 ID 顺序 |
| --- | --- |
| 固定拼音，逐页 | AQ、BJ1 / BJ2、GZ / HZ、SH |
| 第一页拼音后，把 BJ1 旧起点套给笔画顺序 | AQ、BJ1、BJ2、AQ、HZ；漏 GZ、SH，AQ 重复 |
| 旧游标对上新规则、规则版不符或新目录版 | 均返回 `CURSOR_RESTART`，不返回混版页 |
| 按笔画从第一页重开 | SH、GZ / BJ1、BJ2 / AQ、HZ，六仓各一次 |

本轮仅验证两个排序规则、模拟的规则版本不匹配和不可变内存目录。未测试实际升级 ICU、HTTP、数据库索引、多租户或在线保留旧快照。
