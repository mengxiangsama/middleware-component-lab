# 仓库列表切换排序方式后，为什么续页会重复和漏项？

**解决什么问题？** 中文仓库列表从拼音切到笔画时，旧页的最后一行不再是新顺序的同一分界。即使同名仓按 ID 排得很稳定，也不能直接续页。

**怎么使用？** ICU4J 按名称再按稳定 ID 排，在游标中绑定排序规则、规则版本及目录版本。不匹配时要求从第一页重开，客户端替换旧页。盘点期间需要读完原名单时，可[限时保留整份有序清单](#retained-directory)。小规模后台可以在 Java 排整份快照；若数据库负责续页，必须先验证数据库排序和应用一致。

[固定拼音分页](../../labs/icu4j-warehouse-pinyin/README.md)验证同名边界；[切换规则与游标复验](../../labs/icu4j-warehouse-cursor-revision/README.md)用真正 ICU4J 发现混页时漏两仓、重复一仓，重新从第一页读时六仓各一次。[最小 Java 实现](../../labs/icu4j-warehouse-cursor-revision/Verify.java)。这两个内存示例未验证实际 ICU 升级、数据库或生产接口。

<a id="retained-directory"></a>

## 盘点清单已经看了一半，后台换序、改名或删仓后怎样读完？

**建议** 先确定盘点是否允许显示短时历史记录。若要求读完最初清单，且允许暂时展示旧名称和已删除的仓库，第一次请求就在服务端按拼音和 ID 排好整版，用 H2 文件库保存行号、原名、ID、权限代号和截止时间。续页按原行号读取，实际调拨前另查当前可用状态。

| 使用条件 | 方案和取舍 |
| --- | --- |
| 目录和规则固定，按同名仓编号稳定翻页 | [ICU4J 全量排序后切页](../../labs/icu4j-warehouse-pinyin/README.md)，无需保留会话，数据变化后不能保证原页边界 |
| 用户主动切换排序，或旧信息必须立即下线 | [版本不符就重开](../../labs/icu4j-warehouse-cursor-revision/Verify.java)，操作简单，会丢失阅读进度。原内存例只核对规则、规则版本和目录版本 |
| 同机重启或第二页回包丢失后仍须读原清单 | [ICU4J 与 H2 保留有序行](../../labs/icu4j-warehouse-cursor-revision/README.md#retained-directory)，每份清单多一次全量快照写入，还需回收过期数据 |

在列表服务用 [Snapshot.start 和 resume](../../labs/icu4j-warehouse-cursor-revision/Snapshot.java) 接入。服务端保留位置，客户端收到重试结果只替换同一页。续查要复验租户、成员和授权代号。撤权再授权、等锁跨截止或本页缺行都要停止续读，重新鉴权。历史可见性不依赖清理任务，丢失快照后只有游标无法还原旧清单。

在仓库根目录运行[验证脚本](../../labs/icu4j-warehouse-cursor-revision/verify_snapshot.sh)。

```sh
sh labs/icu4j-warehouse-cursor-revision/verify_snapshot.sh
```

[两次 JVM 运行与多连接断言](../../labs/icu4j-warehouse-cursor-revision/VerifySnapshot.java)在 2026-12-23 使用 macOS arm64、JDK 21.0.5、ICU4J 79.1 与 H2 2.5.252 实测。首屏 AQ、BJ1，重启后可续 BJ2、GZ 和 HZ、SH，新版已改名 BJ2 并移除 GZ。重复编号回滚，两个请求重试结果相同。合成目录与整份授权，未接真实权限、跨机存储或 HTTP 接口。
