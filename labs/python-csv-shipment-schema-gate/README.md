# Python csv：发货对账先验表头和行宽，再验父单与明细

## 这个组件在项目中解决什么问题

合作方 CSV 中两个列都叫“订单编号”，一个实际是父单、一个是明细。Python `DictReader` 按字典装行时，后一个可能覆盖前一个。即使打开 `strict=True`，也不等于校验了表头和每一行列数。目标是拒绝歧义文件，合法文件保留同一父单的两条明细、SKU 与件数。

## 怎么使用

1. 约定明确且唯一的列名，订单、明细均按文本处理。读取 UTF-8 BOM 时使用 `encoding="utf-8-sig", newline=""`；先检查表头，不按相同列名猜角色，也不从明细号剪后缀来填父单。
2. 给 `restkey` 与 `restval` 各用独立哨兵，拒绝长/短行；空备注是空字符串，不等于行尾缺列。再核对父子关联、明细唯一、SKU 和件数。列顺序可改变，但列集合不得变。
3. 先验证整批，再交给事务或暂存后的发布步骤。样例将合成批次保存在内存，出错不替换原结果；生产大文件可暂存流式校验，不能边校验边直接落正式结果。

```python
reader = csv.DictReader(stream, restkey=extra, restval=missing, strict=True)
if Counter(reader.fieldnames or []) != Counter(expected_headers):
    raise ValueError("invalid header")
```

仓库根目录执行，需 Python 3，无第三方依赖：

```sh
python3 -B labs/python-csv-shipment-schema-gate/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 实测：重名时普通字典读取把 19 位父单换成带 `-1` 的明细。修正表头、打乱列顺序后，两条后缀 `-1/-2`、SKU-002/009、2/5 件及带引号的中文换行备注都正确。重复/缺失表头、长短行及重复明细均拒绝并保留上一结果。只验 CSV 合同，不等于 Excel 列类型、特定平台模板或现有 Java 导入已验证。

参考：[Python csv.DictReader](https://docs.python.org/3.12/library/csv.html#csv.DictReader) · [CPython 3.12 实现](https://github.com/python/cpython/blob/3.12/Lib/csv.py) · [Java Commons CSV 对账](../commons-csv-shipment-import/README.md)
