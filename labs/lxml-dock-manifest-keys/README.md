# lxml XMLSchema：拒绝找不到月台或同一月台重复的包裹

**解决什么问题？** 买家同一个短运单号可以出现在不同月台的独立批次。月台清单仅校验字段类型不够，还要拒绝不存在的月台和本月台的重复单，避免对账错归或重复计件。

**怎么使用？** 在可信的 XSD 中给月台 ID 定义 `xs:key`，给包裹的（月台、运单）定义复合键，并用 `xs:keyref` 将包裹的月台字段连回清单。Python 先以 lxml 的 `XMLSchema.assertValid` 校验整份 XML，再汇总、替换旧账单。含默认命名空间的 XML，在 XSD 的 selector 中仍须显式写命名空间前缀；属性没有默认命名空间。

```python
schema = etree.XMLSchema(etree.parse("manifest.xsd"))
schema.assertValid(document)
# 整份合法后才按月台汇总。
```

## 最小运行

安装 lxml，见 [manifest.xsd](manifest.xsd)，从仓库根目录运行：

```sh
python3 -B labs/lxml-dock-manifest-keys/verify.py
```

本机脚本验证未登记月台、同月台重复运单和重复月台声明均拒绝，旧东仓 1 件不变。同一个文本运单号 `000021` 在不同月台合法，东 2、西 5、总数 7。这里只验证可信固定 XSD、合成 XML 和内存结果，不验证报文签名、生产数据库的并发唯一性、上传体积或真实月台。

[lxml XMLSchema](https://lxml.de/validation.html#xmlschema) · [XML Schema 标准的身份约束](https://www.w3.org/TR/xmlschema11-1/#cIdentity-constraint_Definitions) · [lxml 上游测试](https://github.com/lxml/lxml/blob/master/src/lxml/tests/test_xmlschema.py)
