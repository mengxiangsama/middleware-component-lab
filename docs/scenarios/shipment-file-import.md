# 发货文件导入，怎样保住文本编号并核对每票货？

**解决什么业务问题？** 重传发货明细时查[跨批登记](#persist-lines)。发货件数变负时核对[逐行件数与整批上限](#units-range)。两份 CSV 合并后发货数量偏大，查[重复明细与重复订单头](#line-guard)。发货结算表的合计正确但件数或单价可疑时，查[结算底单核对](#settlement-inputs)。月台 XML 同票计了两次时，查[运单标识与复合键](#dock-xml)。承运商 CSV 总数正确也可能错单或错仓，见[逐票核对](#csv-manifest)。供应商发来一张 XLSX 时，同订单内有两条发货行，行号末尾是 `-1`、`-2`，运单号可能有前导零。Excel 把号码存成数值时可能已改掉长号，把 `000123` 和 `123` 当一个号码也会串单。重复上传时只接受相同内容，不能把已登记的运单静默盖掉。

**建议怎么使用？** 模板的订单号、发货行号、运单号都存**原始文本**。Java 用 POI 按表头校验单元格原始类型，拒绝数字、公式和缺格，明确报告坐标；校验完整小表后，MySQL 用「供应商＋订单号＋发货行号」唯一定位，写字符串。原运单一致是重放，不再插入；不一致则整批回滚并核查，改运单另走授权流程。若一批本就需要多份文件，先确定每份应包含哪些记录，另见[按分片验单与整批提交](#multi-file-batch)。

| 方案 | 适用条件与取舍 | 本库证据 |
| --- | --- | --- |
| Python csv 核对父单和明细 | 内存能容纳的非空整批，有独立出库明细。无需数据库，发布需另做事务 | [同名列、整行丢失、SKU 互换](#csv-line-manifest) |
| DuckDB 核对 CSV 与独立出库清单 | 单个承运账户、每票一行、单发布者。适合完整快照报表，不能代替交运登记 | [等量换单、错仓和回滚](#csv-manifest) |
| DuckDB 按发布回执区分零票和未发布 | 有独立封账凭据，能串行发布完整快照 | [仅表头验收、提交前后退出和迟到重试](#csv-zero-release) |
| JDK 严格校验本地化运费 | 已知模板语言和币种；先校验完整格式再转分 | [JDK 导入货币格式](#localized-freight-decimal) |
| jq 核对 JSON 与独立出库清单 | 小批量、同一承运账户、每票一行；数字或丢零编号不放行 | [文本运单逐票校验](#json-waybill-manifest) |
| Java POI ＋ MySQL 原子导入 | Java 后端、MySQL，小表需要一次导入全成或全退 | [真实 XLSX 到 MySQL](../../labs/poi-shipment-literal-id/README.md#mysql-import)，保留长号、后缀和零，验证重放、冲突和回滚 |
| 明确模板版本并拒绝重复表头 | 同名列无法安全推断；先反馈两个坐标，拿到有区分的表头再导入 | [合成中文模板到 MySQL](../../labs/poi-shipment-literal-id/README.md#duplicate-headers)；无供应商原件或 EasyPOI 验证 |
| Spring multipart ＋ POI ＋ MySQL 单文件请求 | 应用约定每次只导入一份 XLSX；按实际文件数校验后才读表，避免两份只导入第一份。 | [HTTP 上传与落库实测](../../labs/poi-shipment-literal-id/README.md#multipart-single-workbook)：同名、异名双文件均 400 且不写库；有效单文件可重放。这个接口未验证多文件导入。 |
| openpyxl ＋ SQLite 多文件整批登记 | 已暂存多份两列运单表，有独立分片清单，需要同批一次提交或全部撤销 | [本机真实文件与事务](#multi-file-batch)，可独立用于已暂存文件。 |
| Werkzeug ＋ openpyxl ＋ SQLite | 单张工作簿传输中断，能固定原件和独立清单，内存能验完整表 | [按整块接续并单独登记](#byte-resume)，收齐后仍须验单。 |
| Werkzeug ＋ openpyxl ＋ SQLite | 每个请求一份完整工作簿，跨重启保留收件进度 | [查缺仓与整批提交](#resume-workbooks)，要求稳定的分仓清单。放弃整批见[撤回未齐上传](#cancel-workbooks)。有收件期限见[自动关闭](#expire-workbooks)，补扫发现到期后遇到时钟回拨见[到期标记](#clock-rollback)。 |
| Werkzeug ＋ openpyxl ＋ SQLite | 同一次请求交齐两份小表，保留重复字段并在整批入库后返回回执 | [回环 HTTP 多表实测](#multipart-batch)，未联调 MySQL 多文件导入。 |
| 先校验文件，不直接写生产数据 | 人工审批或格式不稳定；只确认能读到哪些字面值 | [POI 文本校验](../../labs/poi-shipment-literal-id/README.md)、[openpyxl 类型对照](../../labs/openpyxl-shipment-text-ids/README.md)，未写业务库 |
| Go 逐票持久化 CSV 进度 | 不可变原件、确定模板，按解析器记录边界记字节进度 | [真实 CSV 重开续读](#go-csv-offset) |
| CSV 与分批任务 | 来源支持约定的 CSV，或文件大到不能用一个事务；要定义进度、部分失败及重复上传的行为 | [Commons CSV 导入字段校验](../../labs/commons-csv-shipment-import/README.md)与 [Spring Batch＋H2 恢复检查点](../../labs/spring-batch-chunk-restart/README.md)为独立例程，不等同于 XLSX＋MySQL 已验大文件 |

导入入口先从已认证账户确定供应商，校验文件数量和字段，再完成模板校验，再进入数据库事务提交。只读核对最终的订单号、行号、运单号和条数；不要先转 `Long`，也不要将错误的数字格简单改格式再重传，请供应商从原始 IDs 重新导出。存入登记表不代表已经向承运商提交或已交运。API 下单超时见[快递下单结果未知](carrier-create-unknown.md)，落库后发事件见[发货 Outbox](shipment-outbox-event.md)。

```sh
sh labs/poi-shipment-literal-id/verify.sh --mysql
```

2026-12-09 在云端用 POI 6.0.0 / JDK 21 / Connector/J 8.4.0 / MySQL 8.0.46 实测。未连供应商、承运商或商城，未测大文件分批、鉴权实现、并发上传或外部发货。

2026-12-10 追加[重复表头实测](../../labs/poi-shipment-literal-id/README.md#duplicate-headers)：A2、B2 同名时报两个坐标，数字行号报 B4，拒绝均无写入；更正后两条带后缀的长号和前导零运单保持独立，重传仅回放。[导入器源码](../../labs/poi-shipment-literal-id/ImportMysql.java)只使用合成中文模板和 POI，不代表已验证聚米或 EasyPOI 的注解。

<a id="dispatch-seconds"></a>
## 发货时间被当成零点，或两个仓相差四年

按秒考核履约时，先按各工作簿自己的日期系统解码，再按约定的仓库时区换算。仅检查 datetime 仍会把纯日期算成零点。对固定的北京时间模板，在写库前用 [openpyxl 时间校验](../../labs/openpyxl-warehouse-date-epoch/verify.py)检查显示到秒且没有解码后的小数秒。日期型日报另收日历日。缺时间退回核对，不能靠重设格式补证。

[运行命令与输出](../../labs/openpyxl-warehouse-date-epoch/README.md#dispatch-seconds) · [整秒断言](../../labs/openpyxl-warehouse-date-epoch/verify_precision.py)。2026-12-24 openpyxl 3.1.5 实测 1900 和 1904 工作簿，拒绝日期样式和隐藏秒数，保留符合模板的零点。仅验证文件预检，不能据此推断实际发货时刻或数据库落库结果。

<a id="multi-file-batch"></a>
## 同批两份发货表都叫 dispatch.xlsx，怎样防止漏收或只导入一半？

**先看这一批约定收几份。** 若接口只接收一份工作簿，沿用上表的 Spring multipart 校验，多传就拒绝。若东仓、西仓各交一份，且出库系统已有每仓的独立清单，按分片号逐份验收。文件名相同不能覆盖，整批总件数相同也不能证明两仓没有互换。

小表已暂存到本机时，可用 [openpyxl 逐片校验](../../labs/openpyxl-shipment-text-ids/import_shipments.py) 和 [SQLite 批次登记](../../labs/openpyxl-shipment-text-ids/register_batch.py)。两列模板为文本运单号和正整数件数，与 Java 的订单行模板不同。先核对分片集合和每片明细，再用[同库事务](../../labs/openpyxl-shipment-text-ids/batch.sql)一次写全部明细和回执。失败后按原批次重交全套。按供应商和批次号查回执，同内容重放不再插入，更换有效分仓方案会报冲突。写入会串行，适合能一次验完的小批次。

按[依赖、示例和结果](../../labs/openpyxl-shipment-text-ids/README.md#multi-file-batch)安装 openpyxl 3.1.5，在仓库根执行 `python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v`。2026-12-15 在 CPython 3.13.7、SQLite 3.50.4 上[实测](../../labs/openpyxl-shipment-text-ids/test_register_batch.py)两份同名表合计四行八件，缺片、重复片、等量错仓均拒绝。最后一行写入失败后回执和明细均为零。同批并发重传只登记一次。这组测试从已收齐的文件开始。HTTP 接收见下节，未验证实际交运。

<a id="multipart-batch"></a>
## 东西两仓同名 Excel 一次上传，怎样防止重复字段被吞掉，没收到响应又怎么查？

**建议先确认上传约定。** 同一次请求必须交齐两份、每片有独立清单、单机串行写入可接受时，使用 [Werkzeug 接收入口](../../labs/openpyxl-shipment-text-ids/shipment_http.py)。由服务端绑定供应商和批次，保留每个文件字段，按序号暂存，交给[同一套验单和事务](#multi-file-batch)。只允许单份的 Spring 接口继续拒绝多传。分多次交齐可用[逐仓收表](#resume-workbooks)。MySQL 多份同事务尚无联调证据。

按[可选依赖](../../labs/openpyxl-shipment-text-ids/requirements-http.txt)和[复现命令与输出](../../labs/openpyxl-shipment-text-ids/README.md#multipart-batch)运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_http.py`。2026-12-15 在 macOS arm64 用 Werkzeug 3.1.9、openpyxl 3.1.5 和 SQLite 3.50.4 [实测回环 HTTP](../../labs/openpyxl-shipment-text-ids/verify_http.py)。两个东仓字段加一个西仓字段返回 400，零写入。第四行被拒后回执、明细均回滚。客户端未读响应就断开时，可按原路径 GET 查回执，再逆序重交仍只有一份回执、四行八件。查不到时先核实批次，可能有提交在途。换有效清单触发 409 时保留原账并核查。只验合成小表，未实现鉴权与清单冻结。

<a id="byte-resume"></a>
## 发货大表传到第 50 MB 断线，能只补传后半段吗？

**解决什么业务问题？** 同一份 XLSX 上传中断或收件进程被强停，客户端的发送位置可能超过数据库已确认的位置。运单不能混入另一份文件的内容，也不能因重试重复登记。

**建议怎么使用？** 单份原件能冻结、上游有独立出库清单、单机有足够内存验完整表且能接受串行写入时，按服务端确认的完整块边界恢复。默认一块 1,000,000 字节。第 51 块断线先 GET，只有确认仍停在 50,000,000 时才从这块起点补传。若进度已前移，按新偏移继续。只缺西仓整张表选[按仓补交](#resume-workbooks)。一次请求足够时优先[整表上传](#multipart-batch)，省去原件冻结与暂存管理。

1. 在可信导出端冻结原件和每块摘要。按[依赖与接入示例](../../labs/openpyxl-shipment-text-ids/README.md#byte-resume)初始化空的 SQLite 专库，执行 [batch.sql](../../labs/openpyxl-shipment-text-ids/batch.sql) 和 [byte_upload.sql](../../labs/openpyxl-shipment-text-ids/byte_upload.sql)。鉴权后绑定供应商、批次、文件描述和独立的运单清单。同批次不混用分仓收件、旧上传入口或其他库。
2. [Werkzeug 接口](../../labs/openpyxl-shipment-text-ids/byte_http.py) GET `/file` 读文件身份及 `next_offset`。客户端核对原件后，从该偏移 POST 完整块。相同块重试不追加，跳块、篡改、同号换表不能续接。文件收齐显示 `READY`，此时正式回执仍为零。
3. 空正文 POST `/commit`。复核原件后用 [openpyxl](../../labs/openpyxl-shipment-text-ids/import_shipments.py) 核对文本运单、件数和重复次数。[同库事务](../../labs/openpyxl-shipment-text-ids/register_batch.py)重查进度，一次写回执和明细并删除暂存块。并发提交只登记一次。断线或锁忙先 GET，仍为 `READY` 且写库故障已解除时只重试提交。已是 `COMMITTED` 则取原回执。文件损坏、换单或清单冲突暂停核查。

仓库根运行 `python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements-http.txt` 和 `python3 -B labs/openpyxl-shipment-text-ids/verify_bytes.py --large`。2026-12-17 在 macOS arm64、CPython 3.13.7、Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4 [实测回环 HTTP](../../labs/openpyxl-shipment-text-ids/verify_bytes.py)。[无压缩合成 XLSX](../../labs/openpyxl-shipment-text-ids/large_workbook.py)在第 51 块写入中强停后补传 5,124,306 字节。核对 1 张回执、420,000 行、840,000 件，逐行比对运单和数量，暂存块归零。另验末行失败回滚和并发重试。未验任意字节截点、分批流式入库、真实网关、跨机恢复或承运商交运。

<a id="resume-workbooks"></a>
## 分两次交发货表，如何只补缺仓、收齐再登记？

**解决什么业务问题？** 东仓交表后进程重启，西仓补交时又遇到回包丢失或写库失败。仓管需要查出还缺哪一份，并确认正式账要么为空，要么整批只出现一次。

**建议怎么使用？** 若能一次交齐，优先用[单请求多表](#multipart-batch)。若每仓单独交一份可信小表、上游能固定独立的分仓清单且单机写入可串行，用 SQLite 保存已验的业务行。整份表是最小重交单位。单份表断在文件中间见[按已收字节恢复](#byte-resume)。MySQL 多文件事务仍缺证据。

1. 在[回执与明细表](../../labs/openpyxl-shipment-text-ids/batch.sql)上应用[进度表和防绕过触发器](../../labs/openpyxl-shipment-text-ids/resume.sql)。在鉴权后给 [resume_app](../../labs/openpyxl-shipment-text-ids/resume_http.py) 绑定供应商、出库批次号、清单及隔离目录。[Werkzeug](../../labs/openpyxl-shipment-text-ids/shipment_http.py) 接收每次一个文件字段，[openpyxl](../../labs/openpyxl-shipment-text-ids/import_shipments.py) 检查文本运单号、件数和重复次数。
2. 对 `/uploads/out-17` 先 POST 字段 `east`，202 只表示东仓已收。重启后 GET 查 `missing`，只补 `west`。最后一份使用[同一写事务](../../labs/openpyxl-shipment-text-ids/register_batch.py)删除进度、登记回执及明细。首次完成返回 201，重交相同内容返回 200。没有收到响应时先查 `COMMITTED`，不能凭晚到的 202 回退状态。
3. 写锁忙时退避后查进度。回滚保留此前已收的分片。清单发生变化或跨批运单冲突返回 409，需恢复原清单或核查旧账。暂存行损坏时停止重试，查原始凭据。未齐批次的主动取消见[按进度撤回](#cancel-workbooks)。超期清理见[固定收件期限](#expire-workbooks)。上游清单冻结未验。

在独立 Python 3.11+ 环境从仓库根执行 `python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements-http.txt` 和 `python3 -B labs/openpyxl-shipment-text-ids/verify_resume.py`。见[依赖](../../labs/openpyxl-shipment-text-ids/requirements-http.txt)、[联调代码](../../labs/openpyxl-shipment-text-ids/verify_resume.py)和[实测输出及官方资料](../../labs/openpyxl-shipment-text-ids/README.md#resume-workbooks)。2026-12-15 在 macOS arm64 用 Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4 实测 9 项。两次并发补交分别收到 201 和 200，最终一张回执、四行八件。末行失败或读锁令提交超时，正式账为空，解除故障后只补西仓即可。未测掉电、生产鉴权或真实交运。

<a id="waybill-ownership"></a>
## 发货表换批次重传，同一票运单怎样只入账一次？

若同一供应商在全部保留历史内保证一票只归一批，建议按供应商启用 SQLite 跨批检查。同批跨仓多行仍可登记。若允许合法跨批拆分，沿用[原批次幂等](#multi-file-batch)，它只防同批重放。承运商回收单号或跨账户重发尚缺少区分交运次数的证据。需要按包裹核销到货件数时转到[子母单签收](shipment-order-line-allocation.md#child-waybill-signoff)。

- 放行上传前由管理端在已有批次库调用 [enable_single_batch](../../labs/openpyxl-shipment-text-ids/register_batch.py)。若旧账已有跨批重复，停止启用并人工核账。默认未启用，原文 `000123` 与 `123` 各自独立。
- [上传入口](../../labs/openpyxl-shipment-text-ids/shipment_http.py) 按服务端清单用 openpyxl 验表。入库时 SQLite 串行写入，末行换仓改量仍撞旧运单时整批回滚并返回 409。保留原账，核准修正后的清单再交。断线先按原批次查回执，避免另起批号。
- 按[依赖、最小调用与输出](../../labs/openpyxl-shipment-text-ids/README.md#waybill-ownership)安装后，在根目录运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_ownership.py`。2026-12-15，SQLite 3.50.4、openpyxl 3.1.5、Werkzeug 3.1.9 [实测](../../labs/openpyxl-shipment-text-ids/verify_ownership.py)冲突后原账仍为 1 张回执、4 行、8 件。另测两条连接竞争只有一批入账。仅限本地只追加小表与串行回环 HTTP，未验证并发 HTTP、实际交运或生产鉴权。

<a id="strict-columns"></a>

## 发货表右侧还有一组运单，为什么前两列验单通过了？

**解决什么业务问题？** 只比 A、B 两列与出库清单，发现不了隐藏的第二列件数，也发现不了右侧另贴的运单。这和[末行少读](#short-sheet-range)、选错工作表是不同问题。

**建议怎么使用？** 若只允许两列，在[openpyxl 读取器](../../labs/openpyxl-shipment-text-ids/import_shipments.py)重置声明范围后先查每行全部实际列。C 列起出现任何非空值就拒绝整份，再由供应商确认版本。只有样式的空列可以保留。正式允许额外字段时，应按版本明确列名与语义。两个件数字段不能由导入器自行选择。

- [一次交齐](#multipart-batch)时任何坏表都会阻止整批登记，修正后按原批号重交。已登记再传坏表也返回 400，只读查询仍能拿到原回执。[分仓补交](#resume-workbooks)则保留已验仓。[字节续传](#byte-resume)的 READY 只表示字节已齐，坏表不会产生登记回执。
- [依赖、运行命令和实测](../../labs/openpyxl-shipment-text-ids/README.md#strict-columns)使用 Python 3.11+。安装实验目录的 `requirements-http.txt` 后，仓库根运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_http.py`。2026-12-19 在 macOS arm64 用 openpyxl 3.1.5、Werkzeug 3.1.9 和 SQLite 3.50.4 [回环联调](../../labs/openpyxl-shipment-text-ids/verify_http.py)，多余列拒收后零行，修正后 1 份回执、4 行 8 件。未验真实供应商。历史回执不能证明旧表没有多余内容。

<a id="short-sheet-range"></a>
## 发货 Excel 首行正常，为什么末行运单没读到？

先区分少传了一份文件、少读工作表尾行、源文件本身缺单。如果单个 XLSX 已收齐，且模板约定在可见的 `shipments` 页填写文本运单号和正整数件数，在写入前用 [openpyxl 检查实际行](../../labs/openpyxl-shipment-text-ids/import_shipments.py)。只读模式下，声明范围即使是 `A1:B2` 也可能挡住第 3 行。`read_shipments` 重置读取范围，检查 A、B 列及[右侧额外内容](#strict-columns)，保留前导零，遇到错误整批拒绝。

有独立出库清单时用 `read_verified_shipments`，按「运单号原文、件数」及出现次数核对，不要求顺序一致。缺单或等量换单时先暂停写入并核对源端。只有文件时无法证明整批齐全。单机登记见[openpyxl ＋ SQLite](#multi-file-batch)。Java 项目另看上面的 POI ＋ MySQL，两种模板和验证范围不同。

按[运行步骤与对照证据](../../labs/openpyxl-shipment-text-ids/README.md#batch-integrity)在虚拟环境安装 openpyxl 3.1.5，运行 `python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v`。2026-12-14 在 macOS arm64、CPython 3.13.7 上[实测](../../labs/openpyxl-shipment-text-ids/test_import_shipments.py)，同一文件从只读到 1 行 2 件恢复为 2 行 7 件，错误尾行定位到 A3 或 B3，真缺行和同总数换单均被清单校验拦下。这一组只验证本地合成 XLSX，未联调供应商或数据库。

## 只传了一份 XLSX，为什么还读到隐藏页，或者回滚后仍有归档？

上传文件数只回答传了几份文件，不限制一份里读几张表。如果使用 AutoPOI，从 [可见页与归档例程](../../labs/autopoi-shipment-sheet/README.md) 接入：用 POI 校验约定名称确实存在且可见，再设置 AutoPOI 精确页名、关闭解析器自动保存，最后由 MySQL 事务登记。建议先决定是否需要保留原始上传，再另外设计归档；不要把数据库失败视为文件删除。

真实的 AutoPOI 2.0.7 例程中，默认读取包含隐藏历史行；指定名字只读一行，但打开自动保存后，MySQL 回滚仍留下带隐藏页的整本文件，目标名字找不到时也可能留档。新增校验拒绝缺页及隐藏目标；关闭自动保存后，失败零业务行、成功仅登记选中页，二者都没有 AutoPOI 归档。未连接聚米或其他供应商，不代表任何生产版本的实际留存。

<a id="lost-upload-receipt"></a>

## 发货表上传断线，怎么知道第一次有没有成功？

**推荐：** 小表且业务行与回执同库时，用「供应商 + 上传请求号」和内容摘要保存首次结果，跟发货行在一个事务内提交。网络断后先[拿原号查已提交回执](#query-original-receipt)，不必立刻重传文件；确需重试时才用原号和同内容。仅靠行唯一键可以保住不重复登记，却分不出第一次插了 2 行、还是本次找到了 2 行。整批语义由业务定义；大表的分批、断点和部分失败不能沿用小表事务假设。

[真实 XLSX、MySQL 与回环 HTTP 实测](../../labs/poi-shipment-literal-id/README.md#lost-upload-receipt) · [可运行源码](../../labs/poi-shipment-literal-id/ImportReceipt.java)：提交后无回包，原号重传仍返 2/0；旧运单冲突连新行和回执一起回滚。没有提交运单给承运商。如果是**调用承运商创建运单无回包**，应查原渠道订单号，见[快递下单结果未知](carrier-create-unknown.md)，不是重传 XLSX。

<a id="query-original-receipt"></a>

### 不重选 Excel，怎么查本次导入？

用已登录供应商和原请求号查主库回执；不上传文件，不提交任务。查到就显示原始登记结果；查不到只能说“未查到已提交回执”，不能自动换号再导入。[可运行的只读查询](../../labs/poi-shipment-literal-id/README.md#query-original-receipt)实测写事务没提交时不可见，提交后回包丢失仍能用只读 GET 取回 2/0，回滚与其他供应商看不到。只代表本地登记，不表示真实发货；鉴权实现与实际聚米接口仍未验证。

<a id="concurrent-upload-receipt"></a>

## 用户重复点击或换了文件，同号的两个上传一起到怎么办？

同一供应商下让 MySQL 用回执主键串行决策。首个事务成功后，同号同业务内容返回首份 2/0，换表返回 409；若首份在提交前回滚，没有形成绑定，等待中的有效文件可成为首份已提交结果。不想重传文件，优先按原号查已提交回执。真正出物流单或外部通知不在这套事务里。

[POI＋回环 HTTP＋MySQL 实测与命令](../../labs/poi-shipment-literal-id/README.md#concurrent-upload-receipt) · [可运行源码](../../labs/poi-shipment-literal-id/ImportReceipt.java)。观察了回执主键的真实锁等待与三种结果；不是高并发压测、生产鉴权或供应商联调。

<a id="cancel-workbooks"></a>
## 发货表只交了一半，怎样撤回并阻止迟到文件重新登记？

**解决什么业务问题？** 东仓已交，西仓未交。操作员决定取消，另一人可能同时上传末份，旧整批入口也可能重试。

**建议怎么使用？** 仅缺文件时继续[补缺](#resume-workbooks)。确实要放弃未齐批次且允许永久保留批次号时，采用 SQLite 同事务登记取消并清暂存。直接删进度会放开整批入口。已提交的批次只查原回执并走纠错流程，取消上传不处理承运商撤单。

1. 在已有续传库加[取消表和两个触发器](../../labs/openpyxl-shipment-text-ids/cancel.sql)。由服务端按授权开启[分仓入口](../../labs/openpyxl-shipment-text-ids/resume_http.py)的 `allow_cancel`。GET 查到 `RECEIVING`，确认缺仓后用这次的 `version` 作为 `X-Upload-Version` 发送空正文 DELETE。
2. [写事务](../../labs/openpyxl-shipment-text-ids/register_batch.py)内重验进度。[取消](../../labs/openpyxl-shipment-text-ids/cancel_upload.py)先完成，迟到的分仓和[整批请求](../../labs/openpyxl-shipment-text-ids/shipment_http.py)都会被拒。末份先完成则保留全部明细。409 后查新状态，进度改变须重新确认。回包丢失先 GET 查 `CANCELLED`，原版本重试只回放一次取消的结果。

在已安装 [HTTP 依赖](../../labs/openpyxl-shipment-text-ids/requirements-http.txt) 的独立环境运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_cancel.py`。[测试代码](../../labs/openpyxl-shipment-text-ids/verify_cancel.py) · [命令、核账 SQL 和输出](../../labs/openpyxl-shipment-text-ids/README.md#cancel-workbooks)。

2026-12-16 在 macOS arm64 实测 Werkzeug 3.1.9、openpyxl 3.1.5 和 SQLite 3.50.4。覆盖并发两种顺序、供应商隔离、清理失败回滚和提交前后强停。取消胜出时无暂存、无正式回执、仅一条取消记录。自动超期见[迟交与补扫](#expire-workbooks)。未验证原号复用、实际鉴权或 MySQL 多文件事务。

<a id="expire-workbooks"></a>
## 分仓发货表超期，怎样拦住迟交并自动清理？

**解决什么业务问题？** 东仓交表后一直缺西仓。后台补扫有延迟，最后一份表可能在截止前送达，却到截止后才排到写锁。

**建议怎么使用？** 确认收件期限固定、批次号不可复用后，在分仓写入和后台补扫两处检查同一截止时间。允许灵活补交时，保留[续传](#resume-workbooks)和[人工撤回](#cancel-workbooks)。一次能交齐则用[单请求多表](#multipart-batch)。

1. 在支持取消的 SQLite 库应用[到期策略](../../labs/openpyxl-shipment-text-ids/expiry.sql)，按供应商配置毫秒窗口。Werkzeug 接收、openpyxl 验单，首份有效分片入库时固定截止时间。旧进度不补算，重传不续期。
2. [分仓 POST](../../labs/openpyxl-shipment-text-ids/resume_http.py)拿到写锁后复核期限。[补扫](../../labs/openpyxl-shipment-text-ids/expire_uploads.py)按截止时间、供应商、批次号翻页取原清单。两条路径共用[关闭事务](../../labs/openpyxl-shipment-text-ids/cancel_upload.py)。清单缺失就保留进度，继续下一页，修复后从头重扫。
3. GET 显示 `expired=true` 时即使仍在收件状态也不要补传。409 或响应丢失后查取消记录与回执。清理失败回滚，再按原清单重试。按回执写入检查时刻裁决，不能承诺提交完成时刻。

从仓库根在已装 [HTTP 依赖](../../labs/openpyxl-shipment-text-ids/requirements-http.txt) 的 Python 3.11+ 环境执行 `python3 -B labs/openpyxl-shipment-text-ids/verify_expiry.py`。见[测试](../../labs/openpyxl-shipment-text-ids/verify_expiry.py)和[配置、核账与实测输出](../../labs/openpyxl-shipment-text-ids/README.md#expire-workbooks)。

2026-12-16，macOS arm64，Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4 联调。末份等待写锁跨过期限，无需先补扫，分仓和整批请求均返回 409，最终一条取消记录、零暂存、零正式回执与明细。按时交齐则一张回执、四行八件。已验单次补扫和翻页，未验生产调度、时钟回拨或原号复用。

<a id="clock-rollback"></a>
## 分仓表补扫已经发现超期，回拨后怎么避免迟交入账？

**解决什么业务问题？** 东仓交表后一直缺西仓。后台扫到超期却取不到原清单，时钟又退回截止前。只依赖当前时钟，西仓迟到的表仍可能完成整批登记。

**建议怎么使用？** 业务认定补扫确认超期后不得重开时，在[固定期限](#expire-workbooks)上增加每批到期标记。锁内提交整页标记，锁外逐个取清单，复核通过才取消。这样会多一次写锁等待。若允许人工延期，改用[人工撤回](#cancel-workbooks)。一次能交齐则可用[单请求多表](#multipart-batch)。

- SQLite 应用[可选迁移](../../labs/openpyxl-shipment-text-ids/expiry-seen.sql)后，现有[补扫入口](../../labs/openpyxl-shipment-text-ids/expire_uploads.py)还要传 `remember_due=True`。只迁移或只读 GET 都不会记录到期。缺清单或清理失败时保留暂存，恢复后按原清单重扫，不能清空进度复用原号。
- Python 3.11+ 安装[HTTP 依赖](../../labs/openpyxl-shipment-text-ids/requirements-http.txt)，从仓库根运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_clock_rollback.py`。见[接入与核账 SQL](../../labs/openpyxl-shipment-text-ids/README.md#clock-rollback)及[实际上传和故障断言](../../labs/openpyxl-shipment-text-ids/verify_clock_rollback.py)。
- 2026-12-21，macOS arm64、Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4。真实回环 XLSX，隔离库注入时间回退。默认路径迟交返回 201，标记提交后同样迟交返回 409，零正式回执和明细。取清单时子进程退出，重扫仍能关闭。未标记的后页仍可能重新收件，未测主机调时、时钟前跳保护或生产调度。

<a id="multipart-stream-owner"></a>

## AutoPOI 解析上传，只关闭实际读过的同一条流

上传入口只调用一次 `MultipartFile.getInputStream()`，用资源块关闭同一条；解析、校验与关闭都成功后才调业务登记。若解析和关闭同时失败，保留解析为主异常，关闭的异常另查。这个问题和带后缀编号误转 Long、重复表头或上传份数不同。

[最小接法与实测](../../labs/autopoi-shipment-sheet/README.md#multipart-stream-owner) · [独立流替身与失败断言](../../labs/autopoi-shipment-sheet/VerifyStream.java) · [工作簿与 MySQL 登记](../../labs/autopoi-shipment-sheet/Verify.java) · [运行入口](../../labs/autopoi-shipment-sheet/verify.sh) · [依赖清单](../../labs/autopoi-shipment-sheet/artifacts.txt)。AutoPOI 和 MySQL 真实联调，上传对象是测试替身，不表示已发现生产泄漏。

<a id="cancel-archive"></a>

## 撤回的发货表移到历史区，旧文件还能重新登记吗？

不能释放原供应商和批次号。少量记录优先原地保留；需归档时先升级读端，同一个 SQLite 写事务移动原凭证，分仓、整批和进度查询都识别历史记录。不要把离线文件当作在线拒收规则。

[接入、运行与实测](../../labs/openpyxl-shipment-text-ids/README.md#cancel-archive) · [迁移](../../labs/openpyxl-shipment-text-ids/cancel-archive.sql) · [归档操作](../../labs/openpyxl-shipment-text-ids/archive_cancel.py) · [业务验证](../../labs/openpyxl-shipment-text-ids/verify_archive_cancel.py)。SQLite、Werkzeug 与真实 XLSX 联调验证归档回滚、取消重放和迟交拒绝；未验异库或清理历史。

<a id="mysql-carrier-account-ownership"></a>

## 不同承运账户有同一个运单号，Excel 会误去重吗？

**先确认编号的真实作用域，再按承运商、账户和文本原号登记。** 同号在两个可靠的独立作用域内可各有一票；两个供应商共享同一承运账户却不能跨批重复。账户来自服务端批准清单，不能由表格选择。编号若在同账户回收，需另核实交运身份，当前例程不接受重用。单供应商 SQLite 另见[原门禁](#waybill-ownership)。

[接入和命令](../../labs/openpyxl-shipment-text-ids/README.md#mysql-carrier-account-ownership) · [DDL](../../labs/openpyxl-shipment-text-ids/mysql-scoped-waybill.sql) · [事务](../../labs/openpyxl-shipment-text-ids/mysql_scoped_waybill.py) · [实际 XLSX 及争锁](../../labs/openpyxl-shipment-text-ids/verify_mysql_scoped_waybill.py)。openpyxl 3.1.5＋MySQL 8.0.46 验证三账户作用域及共享账户跨批冲突，全批回滚、原样重放。合成账户，未验线上或承运商。

<a id="kv-chunk-receipts"></a>

## 导入分片已经落库，进度写入超时，怎样避免重复加行数？

**解决什么问题？** 先确认提交了 10 行，没收到进度更新结果后得重试。其余两个 Worker 同时确认 2 行和 3 行。正确累计是 15，不因第一片重试变 25，也不因写覆盖变 12 或 13。

**建议怎么使用？** 小批次可用 JetStream KV 同一个 key 保存固定分片清单、已处理标记和累计值。只有导入库提交后才能凭持久化回执更新 KV。CAS 失败时重读，超时也用原回执查。导入落库和进度不是一个事务；大批次、长留存或要求与导入强一致时，优先查数据库的逐片回执，不用 KV 进度代替。

[接入和运行](../../labs/nats-kv-cas/README.md#receipted-progress) · [条件写入](../../labs/nats-kv-cas/receipted_progress.py) · [真实 Broker 验证](../../labs/nats-kv-cas/verify_progress.py)。JetStream 2.15.3 实测并发、调用方模拟丢结果、摘要冲突和正常重启；未实测 Excel 导入库联调、真实丢包或集群。

<a id="csv-manifest"></a>

## 发货 CSV 总数都对，怎样查出两张运单发错了仓？

**解决什么业务问题？** 两票各 2 件，东西仓对调。总票数、总件数甚至分仓件数都没变。只看解析日志或合计会放行。如果只有汇总，没有独立出库明细，无法证明每票都正确。

**建议怎么使用？** 已有可信出库清单、每票一行、一个承运账户、每版为非空完整报表时，在导入任务接收完文件后、更新报表前，用 DuckDB 比对文本运单号、件数、仓库和出现次数。两边分别做 `EXCEPT ALL`，有缺失或多余就保留旧版。若是 XLSX，先查[工作表漏行](#short-sheet-range)。需要防止同一运单跨批登记时，查[交运归属](#waybill-ownership)。

单发布者调用 [publish](../../labs/duckdb-shipment-csv-rejects/manifest.py)。同版同内容换序可重放，同版换清单或迟到旧版拒绝。中断后重开核对 `current_report` 的版本及 `current_shipments` 的明细。已提交就核账，未提交再用原清单重试。修正已发布内容需审批新版本。允许零票时另见[封账回执](#csv-zero-release)。

在独立 Python 环境安装[固定依赖](../../labs/duckdb-shipment-csv-rejects/requirements.txt)，运行 `python3 -B labs/duckdb-shipment-csv-rejects/verify_manifest.py`。见[最小调用和关键输出](../../labs/duckdb-shipment-csv-rejects/README.md#csv-manifest)、[总量对照](../../labs/duckdb-shipment-csv-rejects/verify.py)及[文件库验收](../../labs/duckdb-shipment-csv-rejects/verify_manifest.py)。

2026-12-18，macOS arm64、CPython 3.13.7、DuckDB 1.5.0。合成 CSV 等量换单、互换仓库和错分件数均被拦截。两个连接实测未提交及回滚后仍读到旧版 1 票 1 件。修正后新版 4 票 11 件，重放不增行。未验证真实供应商清单、并发发布或仓储交运。

<a id="csv-zero-release"></a>

## 发货 CSV 只有表头，怎么区分零票和漏传？

**解决什么业务问题？** 昨日一票，今日确实无货。按运单明细找最大版本仍显示昨天的一票。若仅凭文件没有明细就把报表归零，漏传和坏行又会被当成已封账。

**建议怎么使用？** 默认继续[逐票核对](#csv-manifest)，拒绝空清单。只有一个承运账户、单个发布者、每版都是完整快照，且出库系统能独立确认该范围和版本已封账、合计 0 票 0 件时，才允许仅表头 CSV 发布。代价是保存每版回执并让报表端按回执选版。实际交运去重另查[运单归属](#waybill-ownership)。

在新 DuckDB 文件上按固定范围建库。接收端传不可变原件和已核验封账信息给 [publish](../../labs/duckdb-shipment-csv-rejects/manifest.py)。普通明细与发布回执同事务提交，零票只写回执。查 `current_report`，没有行表示尚未发布，旧版表示本期未到，目标版有零票凭据且计数为零才可显示零票。提交后丢响应可同证重试。旧版迟到、同版换证、跨版复用审批号均拒绝。修正要另发新版。

按[依赖、调用与结果核对](../../labs/duckdb-shipment-csv-rejects/README.md#zero-release)准备虚拟环境，从仓库根运行[文件库验收](../../labs/duckdb-shipment-csv-rejects/verify_zero.py)。

```sh
.venv/bin/python -B labs/duckdb-shipment-csv-rejects/verify_zero.py
```

2026-12-21，macOS arm64、CPython 3.13.7、DuckDB 1.5.0。合成封账记录与 CSV。提交前退出保留第 1 版 1 票，提交后退出可查第 2 版零票，后续第 3 版 4 票 11 件不被迟到零票覆盖。未接真实审批，未验旧库迁移、多发布者或掉电。

<a id="sqlite-nested-import-receipt"></a>

## 包裹导入释放保存点以后能回成功吗？

不能只看内层 RELEASE。SQLite 延迟外键可以让子页先写包裹，父运单仍要在外层提交前补齐。把回执留在同事务，外层提交成功后才对外确认；提交失败先回滚。外层本身是 SAVEPOINT 时，最外层 RELEASE 就负责校验和提交。

2026-12-19 真实 SQLite 3.55.0：内层释放后仅写连接看到回执；缺运单导致外层提交失败，观察端仍无回执。补齐原批后才看到运单 101、包裹 501 和一个回执。[接入与证据](../../labs/sqlite-shipment-foreign-keys/README.md#nested-release) · [两连接断言](../../labs/sqlite-shipment-foreign-keys/test_nested_release.py)。

<a id="merged-waybill"></a>

## 发货表上同一票运单跨两行合并，第二行空白能直接填上一票吗？

**不能。** 要区分真正落在合并范围里的空白与没有运单号的裸空白。兼容已批准的三列小表时，用 openpyxl 识别运单列数据区的纵向合并，只取其左上角的文本运单号。对裸空白、身份列合并、公式或错票拒收。用独立出库清单核对每个发货明细号的运单和件数，不能只核对总件数。

实际 XLSX 测得两票三行共 4 件；错误移动合并范围，件数仍等于 4，但第二条明细挂错票，被清单拦截。[使用方法、固定依赖与命令](../../labs/openpyxl-shipment-merged-waybill/README.md) · [整表解析门禁](../../labs/openpyxl-shipment-merged-waybill/import_rows.py) · [验收](../../labs/openpyxl-shipment-merged-waybill/test_import_rows.py)。未联调写库或承运接口。如果能统一供应商模板，优先逐行填写文本运单号。

<a id="merge-content"></a>

## 合并运单的下行仍存着另一票，为什么全表核对还能通过？

**先检查原文件中的非首格，再继承左上角。** 正常模式读取 A2:A3 时，A3 可能变成空占位。若 A2 恰好与批准清单一致，按 A2 填入两行再核对就看不到 A3 里残留的另一票。

能修改上游时优先逐行填文本运单。兼容合并小表时，在 [prepare_xlsx](../../labs/openpyxl-shipment-merged-waybill/import_rows.py) 对同一份字节再用只读模式检查 A 列。非首格还有值就整份退回，要求发货方按原始明细确认归属、清除残留后重交。不能直接打开另存并当作已复核。

[复现脚本](../../labs/openpyxl-shipment-merged-waybill/verify_visibility.py) · [命令与对照结果](../../labs/openpyxl-shipment-merged-waybill/README.md#merge-content)。2026-12-27，openpyxl 3.1.5，旧实现放行了残留 000099 的文件。修正后另一票、公式、相同编号和数字零都被拒收。未测厂商客户端或数据库写入。

<a id="visible-detail"></a>

## 发货表复核只看到三件，导入却有四件，能跳过隐藏行吗？

**建议整份退回复核。** 仅针对[合并运单三列模板](#merged-waybill)且要求人工逐行确认的批次。清单和全表一致也可能有一件藏在合并区的第二行。只导可见部分会漏发。上传后在 [prepare_xlsx](../../labs/openpyxl-shipment-merged-waybill/import_rows.py) 检查表头、明细和 A:C 列的隐藏标记，要求展开重交并重新逐行核对。能换模板时优先逐行填票。允许隐藏辅助列的合同需另定范围。

[配置、输出及恢复](../../labs/openpyxl-shipment-merged-waybill/README.md#visible-detail) · [示例](../../labs/openpyxl-shipment-merged-waybill/verify_visibility.py)。2026-12-23，macOS arm64、Python 3.13.7、openpyxl 3.1.5，安装实验目录依赖后运行 `python3 -B labs/openpyxl-shipment-merged-waybill/verify_visibility.py`。已验隐藏明细、分组和默认隐藏拒收，改正后两次均为三行四件，改量被拦截。未验证 Excel 界面和写库幂等。

<a id="saved-filter"></a>

## 发货表没有隐藏行，但还留着筛选条件，可以导入吗？

**要求人工逐行确认时，先退回清除筛选。** 合并运单模板中，按明细号筛选可能只匹配三件，原表和独立出库清单却都有四件。仅核查隐藏行不能确认操作员看过全表。不要替用户清条件后直接发货，也不要按筛选结果截取。

在 [prepare_xlsx](../../labs/openpyxl-shipment-merged-waybill/import_rows.py) 读取合并区之前检查工作表和表格对象，清除筛选并重新复核后整份重交。只有下拉范围时继续做逐行清单核对。若业务允许部分发货，另取该批批准明细。无需人工复核的系统直连文件按双方约定判断是否接受筛选元数据。

[复现脚本](../../labs/openpyxl-shipment-merged-waybill/verify_visibility.py) · [命令和结果](../../labs/openpyxl-shipment-merged-waybill/README.md#saved-filter)。2026-12-27，openpyxl 3.1.5 实测工作表列表条件、动态条件、表格条件和筛选模式均拒收。清除后两次均返回三行四件。仅验证文件解析，未操作 Excel 或写入业务库。

<a id="strict-freight-replay"></a>

## 运费补录用 INSERT IGNORE 去重，为什么这票变成了零运费？

**不要把原样重放和坏值都交给 IGNORE。** MySQL 8.0 严格模式下，坏运费仍可能在 IGNORE 时以警告落成零。仅对批准的账单行，先校验文本运单和整数分，再用同一个 InnoDB 事务普通 INSERT。遇到 1062 锁定读原行，金额相同算重放，改变金额就整组回滚；缺省和真实 0 不是一回事。

[固定依赖与核账](../../labs/mysql-freight-replay-strict/README.md) · [最小表](../../labs/mysql-freight-replay-strict/schema.sql) · [事务](../../labs/mysql-freight-replay-strict/import_bill.py) · [真实 InnoDB 实测](../../labs/mysql-freight-replay-strict/check.py)。修正后 3 票共 2,050 分，同账单重放不新增。不适用于改写已确认金额、真实承运商联调或全账单结算。

<a id="parquet-fee-unit"></a>

## 运费 Parquet 的列名相同，旧版是分、新版是元，能直接求和吗？

**不能只按列名合并。** 用独立批准的文件版本清单锁定单位：DuckDB 校验字段类型，旧版直接取整数分，新版定点金额乘 100。再按原文本运单核对明细、已知数和总行数；空不是零。类型和文件名不能代替版本依据。

[依赖、调用和运行](../../labs/duckdb-parquet-schema/README.md#fee-unit-contract) · [版本映射](../../labs/duckdb-parquet-schema/fee_units.py) · [真实 Parquet 与合计对照](../../labs/duckdb-parquet-schema/test_fee_units.py)。直接相加得混用单位的 2525.00；分版归一后应为 5000 分、已知 3/4，另含真实零和未知。未联调运费账单或发布。

<a id="zstd-pipeline-publish"></a>

## zstd 管道显示成功、件数也对，为什么接收端还是不能发布？

zstd 可在末尾报错之前写出正文；Bash 的默认退出码只跟最后一段。先暂存，等 zstd 自己退出 0，再按批准清单逐票比对，最后才替换现行文件。单用 `pipefail` 不能回滚已写内容，单用 `zstd -t` 或总件数也发现不了错票。

[命令和实测](../../labs/zstd-warehouse-frame-boundaries/README.md#cli-publication-gate) · [本机暂存发布](../../labs/zstd-warehouse-frame-boundaries/publish_csv.py) · [管道与清单对照](../../labs/zstd-warehouse-frame-boundaries/test_publish_csv.py)。坏尾仍输出 7，完整错票也得 7，两种都保留旧版 1 件；只有正确两票 7 件才发布。未测外部存储或并发。

<a id="json-waybill-manifest"></a>

## JSON 运单快照：字面值看起来正确也不能按数字去重

JSON 上游将两个相邻的 19 位运单号按数字输出。实测 jq 1.7 直读能区分，但对数字做 `+ 0` 后合并成一个；件数相加仍是 7。适配层直接输出文本，jq 在登记前按独立批准清单核对「仓、票、件」，拒绝数字编号、丢零、等量换票或错仓。真实 jq 通过样本结果为 3 票、7 件；未接承运商或数据库。

[教程](../../labs/jq-shipment-manifest-keys/README.md) · [校验过滤器](../../labs/jq-shipment-manifest-keys/gate.jq) · [可运行对照](../../labs/jq-shipment-manifest-keys/verify.sh)

<a id="localized-freight-decimal"></a>

## 模板用逗号作小数点，为什么 17.49 被读成了 1749 欧元？

JDK DecimalFormat 可只读前半，也能完全接受错误分组。按可信模板固定 Locale、币种和数字格式，确保分组正确、读完整串，然后用 BigDecimal 精确转成分。实测 10 种坏批保留旧版，新批 3 单共 125199 欧分且有一票合法为零。只验证入库前解析，不代替 [MySQL 补录与回滚](#strict-freight-replay)。

[接入与命令](../../labs/jdk-localized-freight-decimal/README.md) · [实跑对照](../../labs/jdk-localized-freight-decimal/Verify.java)

<a id="go-csv-offset"></a>

## 中文备注里有换行，发货 CSV 登记一半怎样重开续读？

底层文件指针可能预读到文件尾，不能当最后已登记位置。Go `csv.Reader.InputOffset()` 表示当前解析器读完一条记录的相对字节末端；重开后要加上初始绝对偏移。与密封文件版本和模板绑定，只有业务提交成功才采纳候选位置。真实 CRLF、多行中文备注，逐票重开得到 3 票 7 件；坏行不出新进度，同长度换原件拒绝。未联调数据库提交。

[接入及运行](../../labs/go-csv-shipment-offset/README.md) · [解析和候选位置](../../labs/go-csv-shipment-offset/checkpoint.go) · [本地续读检验](../../labs/go-csv-shipment-offset/checkpoint_test.go)

<a id="sqlite-targeted-replay"></a>

## 重试没报错但发货批只存了一半，怎样拦下？

要求本批全成全退时，不用 `INSERT OR IGNORE` 代表重试。SQLite 指定原请求键处理冲突，再核对原内容；坏件数、同键改内容和其他唯一键冲突都回滚本次新增。此前的合法记录不被覆盖。

[接入与运行](../../labs/sqlite-shipment-targeted-replay/README.md) · [表定义](../../labs/sqlite-shipment-targeted-replay/schema.sql) · [两连接实测](../../labs/sqlite-shipment-targeted-replay/verify.py)：错误路径只存 1 票，正确路径坏批 0、修好 2、原样重投 0。本例仅验证本地 SQLite 登记，与上面的真实 XLSX 到 MySQL 不是一个入口。

<a id="sqlite-calendar-date"></a>

## 发货表写了 2 月 30 日，怎样拦截串到 3 月？

交付格式确实是本地日历日时，保存原始文本，要求日期格式固定且规范化前后完全一致。SQLite 的 `CHECK` 接受 NULL 表达式，因此用 `date(原文, '+0 days') IS 原文` 配合 NOT NULL、格式与年份约束。坏行报错并回滚整批；不能自动把无效日期改到下月。带时间和时区的输入另用明确的转换规则。

[接入和运行](../../labs/sqlite-shipment-calendar-date/README.md) · [DDL](../../labs/sqlite-shipment-calendar-date/schema.sql) · [真实 SQLite 小批回滚](../../labs/sqlite-shipment-calendar-date/verify.py)。宽松检查把 2026-02-30 归到 2026-03-02；严格约束拒绝错日和解析异常，修正后闰日与平年末日数量正确。未验证供应商原件或 MySQL。

<a id="parquet-required-fees"></a>

## 运费 Parquet 缺必填列，为什么行数正常、总账却少了一仓？

`union_by_name` 为缺列补 NULL，金额的 SUM 会忽略它；空分片缺列甚至没有 NULL 行可数。封账前按已冻结的文件清单逐个核对运单和整分列，再读合并结果拦 NULL。可选优惠按覆盖率显示是另一口径，不能用于此必填费用；单位真的更改则先[按来源版本转换](#parquet-fee-unit)。

[接入与命令](../../labs/duckdb-parquet-schema/README.md#required-freight-column) · [DuckDB 本地断言](../../labs/duckdb-parquet-schema/test_required_fee.py)：旧路径得到部分合计 1200 分；缺列分片（包括空文件）或 NULL 金额保留上版 1400 分；修复成两票后提交 2100 分。未接真实账单、对象存储或并发发布。

<a id="mysql-restored-shipment-orphans"></a>

## 备份恢复后开启了外键，为什么仍有包裹指向不存在的本账户运单？

MySQL 重新打开外键检查不回扫已有记录。按承运账户加文本运单核查，不要只查同号；导入批次先暂存并整批查孤儿，不通过保留已发布数据。获准补齐原账户父单后重核，正式写连接始终保持外键启用。

[接入和命令](../../labs/mysql-shipment-restore-foreign-key/README.md) · [复合外键表](../../labs/mysql-shipment-restore-foreign-key/schema.sql) · [核对 SQL](../../labs/mysql-shipment-restore-foreign-key/orphans.sql) · [真实 MySQL 反例与修复](../../labs/mysql-shipment-restore-foreign-key/check.py) · [隔离启动](../../labs/mysql-shipment-restore-foreign-key/verify.sh)。2026-12-21 实测旧孤儿没有自动消失，新错行报 1452；正确入口拒绝整批，补父单后发布 3 条。非实际备份系统或生产数据。

<a id="approved-parquet-bytes"></a>

## 运费附件核对完列结构后，同名文件又被换掉

**推荐：固定批准版字节，再让 DuckDB 验列和出账。** 一次打开源文件复制到私有目录，核对批准清单的长度与摘要，后续两次查询都用副本。DuckDB 管 schema、运单及金额核对和事务提交，报告只从已提交明细算合计。外部对象库能固定不可变版本时，直接读批准版本会更省存储；不要在验列后重读可覆盖的共享路径。

依赖 DuckDB 1.5.0；运行 `python3 -B labs/duckdb-parquet-schema/test_approved_files.py`。2026-12-22 云端本地 Parquet 实测：同长度、同结构换件让原路径读出 3100 分，固定副本后仍发布批准的 2100 分；错件、截断、预算不足与提交前失败都保留旧报 1400 分。见[接入和限制](../../labs/duckdb-parquet-schema/README.md#approved-file-bytes)、[固定并发布](../../labs/duckdb-parquet-schema/approved_files.py)、[换件实测](../../labs/duckdb-parquet-schema/test_approved_files.py)。未接真实审批、远端对象存储或多进程发布。

<a id="legacy-tracking-text-recovery"></a>

## 两张运单的前导零在旧库丢了，别直接补零

**推荐：用已审核原件的稳定来源行号恢复运单身份。** SQLite 的旧整数 42 无法区分原来的 `000042` 和 `42`。有独立旧行与包裹引用时，在应用读原件并核对完整行号和金额，再在一个 SQLite 事务里切换明细和包裹关联。若旧库已吞掉原行或没有独立原件，先查业务回执，不猜号发布。

运行 `python3 -B labs/sqlite-strict-any-shipment-identity/test_recover.py`。2026-12-22 SQLite 3.55.0 真实 WAL 验证，两票 2100 分按原号关联 3 包，缺行、错误清单、写锁忙和提交前失败保留旧报 1400 分。详见[接入与限制](../../labs/sqlite-strict-any-shipment-identity/README.md#recover-text-id)、[发布实现](../../labs/sqlite-strict-any-shipment-identity/recover.py)、[双连接断言](../../labs/sqlite-strict-any-shipment-identity/test_recover.py)。仅本地合成数据。

<a id="shipment-csv-strict-utf8"></a>

## 运费金额正确，备注变成 �，还能入账吗？

如果约定 UTF-8，先区分输入是不是坏字节。Commons IO 去 BOM，Java 严格解码，Commons CSV 再验表头、记录与金额。读到坏字节整批拒绝，不留半份账；合法输入里原本就有的 `�` 保持原样。只有完整读取和核对成功才发给下一步。

[接入和运行](../../labs/commons-csv-shipment-import/README.md#strict-utf8) · [导入代码](../../labs/commons-csv-shipment-import/src/main/java/io/github/middlewarelab/shipmentcsv/ShipmentImport.java) · [实测](../../labs/commons-csv-shipment-import/src/test/java/io/github/middlewarelab/shipmentcsv/ShipmentImportTest.java)。Java 21 实测文件后段坏字节被拒，旧读法却返回两条费用；仅合成 CSV，未接业务库。

<a id="batch-returning-receipts"></a>

## Python 批量入库没有包裹回执，能按行号查吗？

可以。保存原文件行号，以「批号＋行号」做唯一键，普通批量写入后同事务按原行查 ID，等提交成功才回。不要依赖 `executemany RETURNING`；实测它报错时第一行还可能留在本事务，必须回滚。即使单条 `RETURNING` 拿到了 ID，外键也可能在提交时才失败。

[接入与运行](../../labs/sqlite-shipment-foreign-keys/README.md#batch-returning-receipts) · [双连接验证](../../labs/sqlite-shipment-foreign-keys/batch_receipts.py)。SQLite 实测第 2、9 行分别拿到 ID 1、2，重发不增行；缺运单提交失败时独立连接仍看不到任何包裹。

<a id="mysql-tracking-text-binding"></a>

## 运单号按文本导入了，为什么 JDBC 查一票会返回两票？

文本列和数字参数比较时，MySQL 可能把值转成数字再比较。承运账户与运单文本一起匹配；Java 属性用 String、JDBC 用 setString。不要把已经丢掉的位数或前导零从数值猜回来。多条匹配先停止导出或改单，不取第一条。

[真实 JDBC 查询与输出](../../labs/mysql-tracking-bind/README.md) · [预处理与绑定实测代码](../../labs/mysql-tracking-bind/TrackingLookup.java)。核对前导零、相邻大号、另一账户及未命中；未接 MyBatis 或业务接口。

<a id="jdbc-batch-rollback"></a>

## 发货文件导入失败，为什么前后两票仍然进了 MySQL？

**每次 flush 不是一次完整导入。** 一份小文件若必须全成或全退，将同一个 JDBC 连接上的所有批写和最终批准放进同一个 InnoDB 事务。异常回滚后用另一连接查原单和新单；不要靠停止后续语句、批写重写或更新计数保证整批原子性。大文件分事务时需另有暂存区及发布边界。

[依赖、配置与前后对照](../../labs/mysql-shipment-jdbc-batch/README.md) · [JDBC 批写与核对](../../labs/mysql-shipment-jdbc-batch/ShipmentBatch.java) · [运行脚本](../../labs/mysql-shipment-jdbc-batch/verify.sh)。MySQL 8.0.46 与 Connector/J 8.4.0 实测：默认自动提交下 B 冲突，A、C 仍进库；停在第一处异常或开启批写重写都留有 A；整笔回滚只剩原 B。未验证 XLSX 解析、提交结果未知或真实交运。

<a id="jdk-upload-original-bytes"></a>
## Java 重发同一批发货表，怎样保证发出去的还是原表？

**先保住原件，再谈重试。** 例如东仓两件已经登记、上传返回 503。重用旧流会发空表；同名文件被换成同为两件的西仓表，即使字节数一样也不能替换原批次。这个问题发生在出站 HTTP 请求体，和接收后 POI 的 Excel 校验、断点续传偏移不是同一层。

用 JDK HttpClient 的 `ofByteArray` 发送固定的小表字节；否则用 `ofInputStream` 从同一不可变版本为每次发送打开新流。重放前确认接口约定，可先用原批次号查回执；只在明确允许重放时用同号同内容重发。接口应把同号异内容当冲突，不覆盖原结果。跨进程保存原件版本与业务回执，接口未承诺重放或原件丢失时不要换号自动重传。

[回环 HTTP 实测、接入步骤及命令](../../labs/jdk-http-shipment-upload-replay/README.md) · [请求体和登记值断言](../../labs/jdk-http-shipment-upload-replay/Verify.java)。同路径换表和已耗尽旧流都被拒绝；原始字节重放返回原回执，原票累计只登记一次。该实验是单进程合成 CSV，不代表测过承运商 API 或生产落库。

<a id="csv-line-manifest"></a>
## 发货 CSV 的父单被覆盖，或者总件数正确却发错 SKU

每个订单有多条明细时，要求合作方分别提供订单编号和明细编号。接收端在写入前调用 [reconcile](../../labs/python-csv-shipment-schema-gate/verify.py)，对照同批独立清单。缺少可信清单时只能检查文件结构，先暂存待核。每票一行的报表用[运单核对](#csv-manifest)，允许零票的完整快照另走[零票封账](#csv-zero-release)。

运行 `python3 -B labs/python-csv-shipment-schema-gate/verify.py`。2026-12-25 CPython 3.13.7 实测，两个 SKU 对调、件数从 2+5 变成 3+4 均保持旧批，修正和换序重传均得到两行七件。[输入约定、输出与发布边界](../../labs/python-csv-shipment-schema-gate/README.md#line-check)

<a id="dispatch-zone"></a>
## 纽约仓出库表有两个凌晨一点半，怎样确认履约时间？

固定北京仓沿用[整秒模板](#dispatch-seconds)。海外仓 XLSX 导入时先用 openpyxl 获取当地时间，再按仓库配置的时区校验。若有两个可能的 UTC 时刻，按该票出库凭据里的偏移选取，缺证据就待核。若时刻根本不存在，退回更正，不能擅自顺延。已有可信 UTC 原始事件时优先使用原始事件。

[单元格校验](../../labs/openpyxl-warehouse-date-epoch/verify.py) · [跨仓示例](../../labs/openpyxl-warehouse-date-epoch/verify_zones.py) · [命令与证据](../../labs/openpyxl-warehouse-date-epoch/README.md#dispatch-zone)。2026-12-26，openpyxl 3.1.5 和 zoneinfo 实测两种日期系统的文件预检，未接真实仓库。

<a id="dock-xml"></a>

## 月台 XML 同一票货计了两次，为什么复合键没报错？

先确认运单在一座月台内唯一，且编号不允许空白。普通字符串会把末尾多一个空格的运单当成另一票。建议在导入服务汇总前用 [XSD](../../labs/lxml-dock-manifest-keys/manifest.xsd) 拒绝空号、空白和格式控制字符，再按月台与运单组合查重。跨月台同号可以保留，同月台的 000021 和 21 也不能转成同一个整数。

若运单应全局唯一，需要改用单列唯一约束。若要发现整票缺失，另看[独立清单逐票核对](#csv-manifest)。单份 XML 校验无法防止两次上传都记账。

2026-12-26，lxml 6.1.1、libxml2 2.14.6 本机两轮通过。原例误收尾空格重复票，东仓算出 7 件。修复后整批拒收，内存旧值 1 件不变，重交后东 2、西 5。[运行与结果](../../labs/lxml-dock-manifest-keys/README.md#identity) · [断言](../../labs/lxml-dock-manifest-keys/verify.py)

<a id="settlement-inputs"></a>
## 发货结算的合计对得上，件数和单价就一定正确吗？

**建议** 一票一行、同币种、无折扣税费的 XLSX 小表，先从独立审批记录取得本批每票件数和单价分。在导入服务写库前调用 [reconcile](../../labs/openpyxl-shipment-formula-cache/statement.py)。仅在输入本身可信且只需避开旧公式缓存时，才单独用[逐行重算](../../labs/openpyxl-shipment-formula-cache/verify.py)。

- 7 件每件 2 分与 2 件每件 7 分都是 14 分。以文本发货单号匹配底单，逐项比较，保留前导零。数量和单价只收正整数字面量。合计公式不执行也不读缓存，明确填写的整数合计须与乘积相同。
- 缺票、重票或末行出错时整批不返回结果。按坐标核实来源，修正后用同一冻结底单重跑。重跑结果稳定，入账端还需用批次与发货单号唯一约束防并发重复入账。同键内容改变应复核。
- 若一票含多行、存在折扣或底单来自上传文件自身，不适用。此处只验金额，不判定操作人可见范围。隐藏与筛选另见[筛选状态](#saved-filter)。

[验证脚本](../../labs/openpyxl-shipment-formula-cache/verify_statement.py) · [安装、命令与输出](../../labs/openpyxl-shipment-formula-cache/README.md#statement)。2026-12-28，openpyxl 3.1.5 实测件数与单价对调被拒，旧缓存 10 分按底单重算 14 分，修正后两票共 26 分。未接实际财务系统。

<a id="line-guard"></a>
## 发货明细拼表后，4 件为什么变成 6 件或 7 件？

订单头与明细分表、整批能放进内存时，在汇总前用 [pandas 校验](../../labs/pandas-shipment-join-guard/verify.py)。先按承运商、订单号、行号检查[明细重叠](../../labs/pandas-shipment-join-guard/verify_lines.py)，再按前两列校验订单头唯一且每行有匹配。重复一条 2 件明细会多算 2 件，重复一个含 3 件的订单头会多算 3 件。两种都应停批核实后重算。若要核对已生成的逐票结果与原始清单是否一致，另查[逐票核对](#csv-manifest)。

[运行命令、输出与边界](../../labs/pandas-shipment-join-guard/README.md#line-guard)（2026-12-29，pandas 2.2.3）。只验内存关联与整批重算，不能保证跨批落库幂等。

<a id="units-range"></a>
## 订单都能匹配，为什么发货合计会变负？

纯出库 CSV 可能混入退货负数，也可能逐行合法、合计超过有符号 64 位。整批可放入内存且目标表用 BIGINT 时，用 [read 和 checked_merge](../../labs/pandas-shipment-join-guard/verify.py) 保留原文，完成[关联检查](#line-guard)后逐行验证，再转定长整数。退货另走有方向的流水。件数合法仍可能发错 SKU，需要独立底单。

[边界测试](../../labs/pandas-shipment-join-guard/verify_units.py) · [2026-12-30 pandas 2.2.3 命令和证据](../../labs/pandas-shipment-join-guard/README.md#units-range)。仅内存预检，失败修正源文件后整批重算。

<a id="persist-lines"></a>
## 两份发货 CSV 都校验通过，重叠的行怎样只登记一次？

单机导入、同一承运商的订单只绑定一个运单且明细不可变时，在 [pandas 关联](#line-guard)后调用 [SQLite 登记](../../labs/pandas-shipment-join-guard/import_lines.py)。按承运商、订单号、明细号查重，重传原文不新增，SKU、数量或运单冲突整批回滚。只做临时报表可用内存预检，文件名或批号无法识别跨批重叠。

[并发和恢复用例](../../labs/pandas-shipment-join-guard/verify_import.py) · [2026-12-30 pandas 2.2.3 与 SQLite 3.50.4 联调证据](../../labs/pandas-shipment-join-guard/README.md#persist-lines)。只登记明细，拆单、更正与真实出库另行建模。
