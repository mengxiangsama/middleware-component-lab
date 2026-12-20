# Python csv：运单号不要用空格子区分「保留」和「清空」

## 这个组件在项目中解决什么问题

仓库收到修改现有包裹的 CSV。P1 不改原号，P2 需要撤掉旧号，P3 改成 `000007`。如果两种空值只靠 CSV 是否带引号表达，同一文件在不同 Python 版本或默认解析器中可能读成相同空串。整批更新时容易误撤或保留作废单号。

## 怎么使用

1. 先确定这是增量修改而非全量快照。约定固定表头 `parcel,tracking_action,tracking_number`。KEEP 保留、CLEAR 清空，两者号码格都空；SET 带合法文本运单。不要把空白动作当 KEEP，也不用占位号码代表空值。
2. 用标准库 `csv.reader`、文件 `newline=""` 读固定模板。入口必须已经确定账户并读到对应当前包裹。按表头和列数检查，拒绝未知或重复包裹、缺动作、动作与号码不符。SET 不把运单转整数。代码示例的号码字符规则只是测试合同。
3. 调 [apply_patch](verify.py) 先生成候选变更，不原地修改此前显示。全部行有效后，真实服务才在事务内按账户、包裹和版本应用。示例以内存字典核对前后，不替代真实事务、并发、来源版本或原号幂等凭证。旧的空值文件字面意义不可证时暂停，要求重导明确动作。

```csv
parcel,tracking_action,tracking_number
P1,KEEP,
P2,CLEAR,
P3,SET,000007
```

从仓库根目录分别运行（无需额外依赖）：

```sh
python3.12 -B labs/python-csv-tracking-actions/verify.py -v
python3.13 -B labs/python-csv-tracking-actions/verify.py -v
```

**2026-12-20 实测**：云端 Debian 13 x86_64、CPython 3.12.16 与 3.13.5，两个版本各通过 2 项，另在 3.12 优化模式复跑。QUOTE_NOTNULL 的写端能区分无引号空值与带引号空字符串；3.12.16 的同模式读端把两者读为 `""`，3.13.5 的同模式读端则为 `None` 和 `""`；默认读法两版都读取为空串。显式动作在两版均保留 P1/000042、撤销 P2、更新 P3/000007；坏动作、串号、重复或缺列不改变原字典。未验证 Excel、第三方解析器、真实数据库和承运商。

参考：[Python 3.12 csv 常量及版本说明](https://docs.python.org/3.12/library/csv.html) · [Python 3.13 csv](https://docs.python.org/3.13/library/csv.html#csv.QUOTE_NOTNULL) · [CPython 官方 csv 测试](https://github.com/python/cpython/blob/3.13/Lib/test/test_csv.py)。
