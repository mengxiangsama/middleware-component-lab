# Python ElementTree：流式读发货 XML 后释放已处理的节点

## 这个组件在项目中解决什么问题

一个发货 XML 有大量直挂在根下的运单。逐条处理后只调用 `clear()` 会清空每个节点的字段，但根节点仍可能留着大量空节点。希望边读边汇总、去掉已经处理完的节点，并且文件缺尾时不发布局部结果。

## 怎么使用

1. 约定根名、命名空间和运单位置。本例是运单直接挂在 `manifest` 下的可信输入；不是通用任意 XML 导入。用 `ET.iterparse(..., events=("start", "end"))`，在运单的 `end` 事件核对字段后累计。
2. 从实际父节点 `remove(item)`。本例父节点为根；若树内结构更深，需要跟踪真实父节点。只对已完整处理的运单清除，不要一看到子字段的结束就清除它。
3. 待完整解析成功才提交报表，出现截断则保留原结果。不要为方便而把全部业务记录存回内存；示例只累计件数和首、尾字符串编号。

```python
# 在运单 end 事件，且已核对它是根的直接子节点之后
total += int(item.findtext(units_tag))
item.clear()
root.remove(item)
```

从仓库根目录运行，需 Python 3.9+，无第三方依赖：

```sh
python3 -B labs/python-elementtree-shipment-detach/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 实测：两组都得到 5,000 单、10,001 件、首尾 `000001/005000`；只 clear 的根有 5,000 个子节点，逐个 remove 的根剩 0。根的结束标签丢失会报错，旧汇总不改变。这里测的是根的对象引用数量，不是内存/吞吐基准，不处理任意外部 XML、嵌套合同或真实承运方。

参考：[ElementTree iterparse](https://docs.python.org/3.12/library/xml.etree.elementtree.html#xml.etree.ElementTree.iterparse) · [CPython 实现](https://github.com/python/cpython/blob/3.12/Lib/xml/etree/ElementTree.py)
