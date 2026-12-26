# lxml XMLSchema：拒绝找不到月台或同一月台重复的包裹

**解决什么问题？** 买家同一个短运单号可以出现在不同月台的独立批次。月台清单仅校验字段类型不够，还要拒绝不存在的月台和本月台的重复单，避免对账错归或重复计件。

**怎么使用？** 先[检查编号内的空白](#identity)。在可信的 XSD 中给月台 ID 定义 `xs:key`，给包裹的（月台、运单）定义复合键，并用 `xs:keyref` 将包裹的月台字段连回清单。Python 先以 lxml 的 `XMLSchema.assertValid` 校验整份 XML，再汇总、替换旧账单。含默认命名空间的 XML，在 XSD 的 selector 中仍须显式写命名空间前缀；属性没有默认命名空间。

```python
schema = etree.XMLSchema(etree.parse("manifest.xsd"))
schema.assertValid(document)
# 整份合法后才按月台汇总。
```

## 最小运行

在独立 Python 虚拟环境执行 `python3 -m pip install lxml==6.1.1`，见 [manifest.xsd](manifest.xsd)，从仓库根目录运行：

```sh
python3 -B labs/lxml-dock-manifest-keys/verify.py
```

本机脚本验证未登记月台、同月台重复运单和重复月台声明均拒绝，旧东仓 1 件不变。同一个文本运单号 `000021` 在不同月台合法，东 2、西 5、总数 7。这里只验证可信固定 XSD、合成 XML 和内存结果，不验证报文签名、生产数据库的并发唯一性、上传体积或真实月台。

[lxml XMLSchema](https://lxml.de/validation.html#xmlschema) · [XML Schema 标准的身份约束](https://www.w3.org/TR/xmlschema11-1/#cIdentity-constraint_Definitions) · [lxml 上游测试](https://github.com/lxml/lxml/blob/master/src/lxml/tests/test_xmlschema.py)

<a id="identity"></a>

## 月台和运单字段都必填，为什么空号和尾空格还能入账？

**建议先确定编号规则。** 对禁止空白、保留前导零的[月台清单](../../docs/scenarios/shipment-file-import.md#dock-xml)，属性必填只能保证存在。原来东仓两行分别写 `tracking="000021"` 和 `tracking="000021 "`，件数 2 和 5，复合键按两个值处理。若合作方允许编号中有空格，应先约定双方认可的比较规则，不能直接套用本例。

1. 在 [manifest.xsd](manifest.xsd) 让月台声明、包裹引用及运单号共用 `identifier`。以字符串保留原文，要求至少一个字符，排除 XML 空白、Unicode 分隔符、控制和格式字符。拒收后请上游核实原票，不自动去空格、合并数量或选一行。
2. 导入端把 XML 字节交给 [verify](verify.py) 的校验与汇总代码。整份通过再替换结果，失败保留旧版。示例只重算内存字典。生产并发入库另需事务、批次唯一键及同批内容冲突检查。
3. 按页首安装依赖，在仓库根运行 `python3 -B labs/lxml-dock-manifest-keys/verify.py`，核对以下输出。

```text
9 invalid identities blocked; old east=1; same dock 000021 and 21 distinct
3 invalid manifests rejected; old east=1 retained; good east=2 west=5 total=7
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、lxml 6.1.1、libxml2 2.14.6。旧版实测误收空号及尾空格重复票。修复后两轮拒绝九份异常清单，包含制表符、不换行空格、零宽空格、空月台及带空格的引用。原有键与引用回归通过，重算同一正确文件结果一致。未验证跨批重放、真实供应商规则或所有视觉相似字符。

[约束说明](https://www.w3.org/TR/xmlschema-2/) · [lxml 校验示例](https://lxml.de/validation.html) · [6.1.1 上游测试](https://raw.githubusercontent.com/lxml/lxml/lxml-6.1.1/src/lxml/tests/test_xmlschema.py)
