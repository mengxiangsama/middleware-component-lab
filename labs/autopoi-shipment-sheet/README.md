# AutoPOI 发货导入：只读取可见业务页，失败不自动留档

**解决什么业务问题？** 仓库上传一份 XLSX，里头既有「待发货」也有隐藏的「历史」。导入不能把历史行当成待发货；若 MySQL 整批回滚，也不能把「没写库」说成「没有留下文件」。

**建议怎么使用？** 在上传校验与业务写库之间，先用 Apache POI 检查约定名称的页存在且可见，再让 AutoPOI 只读那一页，并关闭解析器的自动保存。校验与解析都用同一份有大小上限的上传内容。MySQL 单独负责发货登记事务；文件是否保留另立规则。

| 做法 | 适用情况及边界 |
| --- | --- |
| 已有 AutoPOI：可见页校验 ＋ `setSheetName("待发货")` ＋ `setNeedSave(false)` | 保留已有 Java 注解，不把「指定名称」误当成可见性校验。输入只含有界 XLSX；不建议照搬内存读取处理超大文件。 |
| 新导入器只用 POI | 可在同一个工作簿对象校验可见页、表头与字面值，控制更直接。文本 ID 与事务见 [已有 POI 例程](../poi-shipment-literal-id/README.md)，不是这次的另一套联调。 |
| 业务要求留档 | 明确只在成功时留档还是也保留拒绝件，以及是否允许包含历史页；事务外单独实现归档、失败恢复、权限和保留期限。不能依靠 MySQL 回滚撤销文件写入；本次未实现这类归档流程。 |

## 接入与运行

1. 保留既有的上传文件数、表头和文本单元格校验；它们和工作簿页签校验并不互相替代。
2. 由 POI 核对目标页名称与 `SheetVisibility.VISIBLE`，不能默认取第一张；缺页或目标隐藏即拒绝。通过后用同一份内容设置 AutoPOI 的精确页名和 `needSave=false`，然后验证读取行。
3. 把通过验证的行交给 MySQL；事务失败后用新连接核对落库行。同时检查解析器归档路径，而不是根据库的行数猜文件状态。`needSave=false` 只关闭 AutoPOI 的整本归档，不代表 Servlet 临时件、图片写入、网关缓存或业务留档都关闭。

从仓库根目录运行（非 root 的 x86_64 Linux，JDK 21 含编译器与 keytool、Python 3、curl、dpkg-deb，需下载依赖和 MySQL 发行包；不用 Docker 或 Maven 缓存）：

```sh
sh labs/autopoi-shipment-sheet/verify.sh
```

[Java 例程](Verify.java) 构造合成 XLSX，隐藏页排第一。脚本用 [固定版本与散列](artifacts.txt)，启动隔离 MySQL；临时归档仅在用完自动清理的实验目录。导入配置见 [JEECG 文档](https://help.jeecg.com/autopoi/annotation/import/)，实现参考 [AutoPOI 发布构件](https://central.sonatype.com/artifact/org.jeecgframework/autopoi) 与 [上游导入源码](https://github.com/jeecgboot/autopoi/tree/master/autopoi/src/main/java/org/jeecgframework/poi/excel)。

## 验证记录

2026-12-11 北京时间，托管 Debian Linux x86_64，OpenJDK 21.0.13.1，AutoPOI 2.0.7、POI 5.5.1、Connector/J 8.4.0、MySQL 8.0.46/InnoDB，回环 TCP/TLS。用单列发货行号模拟登记，不是聚米的真实文件或发货接口。

| 路径 | 解析 | 数据库与文件 |
| --- | --- | --- |
| 默认不指定页，自动归档关 | 隐藏历史 `000099-1`、待发货 `000042-1` | 此路径未登记，未产生归档 |
| 指定可见页，自动归档开 | 只有 `000042-1` | 写入后真实主键冲突导致整笔回滚，另连数据库读到 0 行；重读归档仍有两页，隐藏行仍可读取 |
| 指定名字不存在，自动归档开 | 0 行 | 不登记仍产生两页归档 |
| 校验可见页，自动归档关 | 缺页、隐藏和深度隐藏拒绝；正确命中 `000042-1` | 失败 0 行／0 归档，成功仅一行／0 归档 |

未验证生产、真实 multipart 配置、供应商模板、图片与外部归档、并发或大文件。本例只补页范围和文件副作用；文本 ID、列结构、租户参数、重放与权限仍需各自校验。

<a id="multipart-stream-owner"></a>

## 发货 Excel 上传只拿一次输入流，解析与关闭成功才登记

**解决什么问题？** 控制器给 AutoPOI 传 `file.getInputStream()`，却在 `finally` 再调用一次 `getInputStream().close()`。上传对象可以每次交出不同的流，这个 `finally` 会关闭没读的第二条，不能保证关闭第一条。

**怎么用？** 在控制器用一次 `try (InputStream owned = file.getInputStream())` 管理真正的输入流。下例通过 [Commons IO 的 `CloseShieldInputStream`](https://commons.apache.org/proper/commons-io/apidocs/org/apache/commons/io/input/CloseShieldInputStream.html) 借给解析器一个不转发关闭的视图，明确控制器负责释放底层流；视图不得逃出该作用域。按已验的业务页、文本编号和字段规则读出并校验行，离开资源块后再提交 MySQL 业务事务。若业务需校验页签可见性或重复读取，应在上传大小限制内做隔离副本，不能假定同一流可以从头解析。独立归档或容器临时件生命周期不由这段代码解决。

```java
List<ShipmentLine> rows;
try (InputStream owned = file.getInputStream()) {
    rows = parseAndValidate(CloseShieldInputStream.wrap(owned));
}
shipmentService.register(rows);
```

解析失败、关闭失败都不登记。二者同时发生时保留解析异常为主，关闭异常在 `getSuppressed()` 里供排查；不要在 `finally` 抛另一条异常盖掉原因。这里把关闭失败定义为本次导入失败，放在业务事务开始前，无需假定能撤销已提交记录。

```sh
sh labs/autopoi-shipment-sheet/verify.sh
```

[可运行的 Spring MultipartFile 测试替身及 AutoPOI 调用](VerifyStream.java) · [制表与 MySQL 登记](Verify.java) · [固定依赖](artifacts.txt) · [运行脚本](verify.sh) · [AutoPOI 2.0.7 发布源码包](https://repo.maven.apache.org/maven2/org/jeecgframework/autopoi/2.0.7/autopoi-2.0.7-sources.jar) · [Spring MultipartFile](https://docs.spring.io/spring-framework/docs/6.1.21/javadoc-api/org/springframework/web/multipart/MultipartFile.html) · [Java 资源关闭与异常规则](https://docs.oracle.com/javase/specs/jls/se21/html/jls-14.html#jls-14.20.3)。

2026-12-16 北京时间，托管 Debian 13 x86_64、JDK 21.0.13.1、Spring Web 6.1.21、AutoPOI 2.0.7/POI 5.5.1、Commons IO 2.21.0、Connector/J 8.4.0、MySQL 8.0.46/InnoDB 回环 TLS。每次获取均返回独立跟踪流。旧写法拿两次，本次有效表解析所用流关闭 0 次、未读取的第二条关闭 1 次。正确入口只取一次且关闭一次：有效表只登记 `000042-1`；坏文件、仅关闭异常、解析及关闭同时失败均登记 0 行；双异常保留解析主异常。原页签选择、实际回滚、归档隔离测试一同运行。未验证 Servlet 临时文件、生产文件描述符泄漏、浏览器或真实供应商模板。

本轮官方依赖端点有瞬时连接超时；按同一清单逐项重试并校验固定 SHA-256 后，运行脚本的同一个 Python/JVM 验证入口。
