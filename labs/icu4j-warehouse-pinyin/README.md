# ICU4J 按拼音稳定分页中文仓库列表

## 在项目中解决什么问题

仓库后台用中文名称展示仓库时，可以让列表按拼音排列。多个仓库也可能共用“北京仓”这样的显示名称。如果两个同名仓库刚好分在两页，后端需要一个固定的次序来决定各自在哪一页。ICU4J 提供中文拼音排序，业务服务用仓库 ID 决定同名项的先后。[ICU 排序规则](https://unicode-org.github.io/icu/userguide/collation/)

## 怎么接入

1. 引入 [POM](pom.xml) 中的 `com.ibm.icu:icu4j:79.1`。用 `Collator.getInstance(ULocale.forLanguageTag("zh-Hans-u-co-pinyin"))` 创建简体中文拼音比较器，调用 `freeze()` 后可在多个请求线程间复用。[ICU4J Collator](https://unicode-org.github.io/icu-docs/apidoc/released/icu4j/com/ibm/icu/text/Collator.html)
2. 在 [WarehouseDirectory](src/main/java/io/github/middlewarelab/icu/WarehouseDirectory.java) 先比较仓库名称，再用唯一且稳定的仓库 ID 比较名称相等的项。这样数据库查出的原始记录顺序发生变化时，同一份数据仍会给出固定顺序。
3. 后端对结果集合应用完整排序后，再按 `offset` 和 `pageSize` 切页。若分页由数据库完成，数据库查询需要提供等价的中文排序规则和同样的 ID 次排序键。实验使用同一份仓库数据，核对多次请求之间的页边界。

## 怎么运行和验证

使用 JDK 17，从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/icu4j-warehouse-pinyin/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/icu/WarehouseDirectoryTest.java)用六条合成仓库记录，每页两条。反转原始输入后再取三页，核对结果顺序和页边界一致。

| 页 | 期望结果 |
| --- | --- |
| 1 | 安庆仓 `wh-aq`、北京仓 `wh-bj-1` |
| 2 | 北京仓 `wh-bj-2`、广州仓 `wh-gz` |
| 3 | 杭州仓 `wh-hz`、上海仓 `wh-sh` |

在 JDK 17.0.16 和 ICU4J 79.1 上实测通过。两笔同名的北京仓按 ID 固定分在第 1、2 页，反转输入没有改变结果。[ICU 79.1 发布记录](https://github.com/unicode-org/icu/releases/tag/release-79.1)
