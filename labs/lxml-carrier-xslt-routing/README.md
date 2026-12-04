# lxml + XSLT：把承运商 XML 状态转成仓库可用的统一结果

## 这个组件在项目中解决什么问题

承运商 A 的状态 10 表示接收，承运商 B 的状态 10 却表示已送达。如果只按状态数字转换，仓库的派件和签收口径会混在一起。lxml 调用实际的 libxslt 引擎，用“承运商 + 源状态”找映射，将找到的和未知的分别输出，并只给目标仓库生成记录。

## 怎么使用

1. 业务方维护[本地可信映射](mappings.xml)，把它与[承运商 XML](carriers.xml)装入同一个临时树。用命名空间定位承运商节点，不信任相同名字但来自另一个协议的节点。
2. 编译[样式表](unify.xsl)后调用 lxml 的 `etree.XSLT`。样式表用 `xsl:key` 匹配承运商标识和状态，承运商长度前缀让组合键没有分隔歧义；仓库范围以 `XSLT.strparam` 传字面量。
3. 下游只处理 `accepted`，把 `unmapped` 交给对账或配置人员，保留原始运单号和源状态。匹配到多个映射应拒绝此次转换，排查配置，不任取一条。实际发布前还应校验输入类型、映射全表和对账条数；本例不直接入库。

在仓库根目录运行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/lxml-carrier-xslt-routing/requirements.txt
.venv/bin/python -B labs/lxml-carrier-xslt-routing/verify.py
```

| 实测输入 | 结果 |
| --- | --- |
| HZ-01，A/10 与 B/10 | 分别转为 ACCEPTED、DELIVERED，运单号保留前导零 |
| HZ-01，A/99 | 进入 unmapped，不混入 accepted |
| NB-01 或不存在的仓库 | 仅本仓记录，或空结果 |
| A/10 有两份配置且本批用到 | 整次转换报错，不返回结果树 |

Debian 13 x86_64、CPython 3.12.16、lxml 6.1.1、libxslt 1.1.43。样式表来自本地可信代码；实验不允许转换访问外部文件和网络。该用法在内存中构建 XML 树，超大文件先参考[Woodstox 分批导入](../woodstox-shipment-manifest/README.md)，结构与字段校验参考 [JAXP + XSD](../jaxp-carrier-manifest-schema/README.md)。没有承运商或生产系统联调。

参考：[lxml 官方 XPath/XSLT 文档](https://lxml.de/xpathxslt.html) · [W3C XSLT 1.0 的 key](https://www.w3.org/TR/1999/REC-xslt-19991116#key) · [上游 XSLT 测试](https://github.com/lxml/lxml/blob/master/src/lxml/tests/test_xslt.py)
