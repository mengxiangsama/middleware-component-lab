# ICU4J：仓库列表从拼音切到笔画，旧游标必须重开

**解决什么问题？** 第一页按拼音显示安庆仓和北京仓 1，下一页之前列表切到笔画排序。直接把旧游标的北京仓 1 当新顺序起点，会漏掉上海仓和广州仓，还会再看到安庆仓。同名仓加 ID 次序只能解决固定排序内的平局。

**怎么使用？** Java 使用 `com.ibm.icu:icu4j:79.1`；比较仓库名再比稳定仓库 ID。这个内存示例的游标只绑定服务端选定的排序规则、规则版本和目录版本，未包含授权范围。下一页读取时先验元数据，再用该版的名与 ID 作为起点。版本不符就让列表从第一页重开，不尝试把旧边界换算成新边界。

1. 用 ICU4J 的 `Collator.getInstance(ULocale.forLanguageTag(...)).freeze()` 生成固定比较器。例程使用 `zh-Hans-u-co-pinyin` 与 `zh-Hans-u-co-stroke`。如果生产设置强度、忽略标点或定制规则，也要纳入规则版本；只记语言或只记 ICU 版本不够。若持久化排序键，应按同一规则生成和比较；数据库索引排序若不等价，不要混作同一个游标。
2. 在列表服务入口读取固定目录版。首屏由这个版本生成游标，续页对照 [最小 Java 实现](Verify.java)：排序规则、运行时规则版及目录都有版本边界，再比较最后一行的名称和 ID。例程游标是服务端内存对象；真实接口还应验证授权范围与查询条件，不信任客户端声明的目录或排序元数据。
3. 不能续查时整个列表重开，客户端替换旧列表，不把新第一页追加在旧页后。若业务必须继续查看当时的清单，并且允许短时展示旧名称，另见[按授权代号保留有序快照](#retained-directory)。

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

<a id="retained-directory"></a>

## 换了排序又删了仓，盘点员能读完首屏那份名单吗？

**解决什么业务问题？** 盘点员按拼音看到安庆仓、北京一仓。后台随后改用笔画排序，把另一条北京仓改成天津仓，又删掉广州仓。盘点需要读完原来的六行，还要能在服务重启或第二页回包丢失后重查。

**建议怎么使用？** 仅对允许短期查看旧名称和已移除条目的小目录保存整版。操作员主动换序、必须立即隐藏旧名称或不能保存历史行时，用前面的[重开方案](Verify.java)。继续旧清单和按新排序重新搜索是两种请求。实际派货、调拨和修改库存都要重新核对当下权限和仓库状态。

### 在列表服务中接入

1. 在服务端取得可信租户与成员 `Viewer`，以及该租户同一版的完整只读 `Directory`。示例权限只有整份目录可读或不可读两种，目录归属必须和访问者一致。依赖为 JDK 21、`com.ibm.icu:icu4j:79.1` 和 `com.h2database:h2:2.5.252`。用嵌入式文件库，首次初始化单独调用 [Snapshot.schema](Snapshot.java)，预置授权行。两个进程依次运行，不开网络监听。
2. 首次请求调用 `start(viewer, directory, ttlMillis)`。复用 [Verify.Listing](Verify.java) 按指定规则比较中文名称，再按 ID 定序。[Snapshot](Snapshot.java) 生成新清单编号，在同一事务写入规则、ICU 规则版本、目录版本、授权代号、绝对截止及行数，把每个位置的原 ID 和名称存到 `listing_row`。因此续页只按整数位置取行，不要求 H2 字符串排序与 ICU 一致。每份名单都要付出全量排序和存储成本。
3. 首屏返回前，服务端保留可信的 `Cursor(清单编号, 已读位置)`。本例每页两行，调用 `resume(viewer, cursor)` 时查原编号下位置更大的两行。重试同一个位置不消耗记录，前端按位置替换重发的页。末页没有下一游标。[验收程序](VerifySnapshot.java) 仅把首屏位置写到私有临时文件，模拟服务端保留它。生产还要把游标与授权、筛选条件绑定，不能接受调用者任意指定的位置。
4. 每次在短事务内锁定当前授权行，再锁定对应清单头。撤权与重新授权都要增加 `epoch`，不复用代号。等锁结束后检查截止，读完再检查一次。到期、权限不符或当前页缺行时返回 `CURSOR_RESTART`，丢弃旧页并重新鉴权。失去权限就停止展示。数据库临时异常时先回滚，恢复后在有效期内重试原位置。重复仓库 ID 引发唯一约束错误时修正源清单再建，失败的清单头和明细一起回滚。
5. `purge()` 只删除已到期的头及其关联行，可重复调用。读取不延长有效期，不依赖清理是否及时。示例使用可控毫秒时钟，实际接入需要跨重启可信且不回退的时间源。授权和截止的判断点在读事务内，已送出的页面无法撤回。

### 运行和验证

仓库根目录执行下列命令，需要 JDK 21、`sh`、支持 `--retry-all-errors` 的 `curl` 和 `shasum`。[脚本](verify_snapshot.sh) 默认以 HTTP/1.1 从 Maven Central 下载并核对两个 JAR，下载失败最多再试一次。也可以把 `ICU4J_JAR`、`H2_JAR` 分别设为对应版本文件的路径，脚本复制到临时目录后校验，退出时清理临时副本、类文件和数据库。

```sh
sh labs/icu4j-warehouse-cursor-revision/verify_snapshot.sh
```

2026-12-23 在 macOS 26.5 arm64、Corretto 21.0.5 实测。第一个 JVM 写入拼音版首屏后正常退出，第二个 JVM 重开同一 H2 文件。新目录为五仓，旧目录仍按原顺序补齐六仓。两个请求同时重试旧第二页，返回行及下一位置相同。用 H2 会话表的 `BLOCKER_ID` 确认撤权和跨截止两次实际锁等待。直接下载运行一次和预置依赖连续三次的业务结果一致。把 ICU 文件误用作 H2 依赖时，脚本在编译前拒绝。下列为关键输出。

```text
ICU 79.1.0.0 H2 2.5.252 (2026-09-23)
CHECK first=[AQ, BJ1] persisted=6
CHECK duplicate_id=23505 rollback=headers:1,rows:6
CHECK new_stroke=[SH, BJ2, BJ1, AQ, HZ] renamed=BJ2 removed=GZ
CHECK reopened=[BJ2, GZ]/[HZ, SH] old_name=北京仓 replay=same
CHECK tenant/actor/revoke/regrant=restart revoke_wait=true new_grant=fresh
CHECK before_deadline=read observed_lock_wait=true at_deadline=restart
CHECK missing_last/middle=restart
CHECK purge=1/0 remaining=3:15 current=read final=0:0
```

- 重复编号触发 `23505` 后库里仍只有原先的一份、六行。等待撤权提交的读请求被拒，重新授权也只能取新清单。
- 时钟从 1999 毫秒推进至截止 2000 毫秒。旧页在清理前已拒读。回收两次各删 1、0 份，三份未到期名单共 15 行仍在。人为删去当前名单末行和中间行，两次续读均拒绝。到 3000 毫秒清完后，清单头和明细均为零。
- 使用真实 ICU4J 和 H2 文件库，仓库和授权数据为合成输入。未验证真实身份系统、按仓授权、HTTP 令牌、目录来源一致性、跨机切换、时钟回拨、断电或实际 ICU 升级。只检查读取页的位置与条数，不能凭此证明同行号下的内容没有被替换。

参考 [ICU4J 排序示例](https://unicode-org.github.io/icu/userguide/collation/examples.html)、[79.1 中文排序测试](https://raw.githubusercontent.com/unicode-org/icu/release-79.1/icu4j/main/collate/src/test/java/com/ibm/icu/dev/test/collator/CollationChineseTest.java)、[Collator 版本](https://unicode-org.github.io/icu-docs/apidoc/released/icu4j/com/ibm/icu/text/Collator.html)、[H2 嵌入式文件库](https://h2database.com/html/features.html)、[锁定查询](https://h2database.com/html/commands.html)、[2.5.252 JDBC 示例](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/test/org/h2/samples/HelloWorld.java)和[会话阻塞字段](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/main/org/h2/table/InformationSchemaTable.java)。
