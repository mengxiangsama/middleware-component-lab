# RapidFuzz：相似标题先找候选，不直接挂球星卡价格

## 解决什么问题，怎么使用

同一球员、系列和编号可能同时有基础版、图像变体、裸卡与评级卡。导入卖家标题时，三个候选都可能有 100 分；若简单取第一名，历史价格可能被挂进错误版本。让 RapidFuzz 只排序候选，实际绑定 `card_id` 时检查已核实的版本和评级字段。

准备 Python 3.11+、pip 和可下载 wheel 的网络。在仓库根目录执行：

```sh
sh labs/rapidfuzz-card-catalog-gate/verify.sh
```

脚本临时安装 RapidFuzz 3.14.7，验证结束移除依赖目录。

## 在哪里接入

1. 从可信来源取标准年季、系列、球员和**文本**编号，作为候选组的键。将不同变体与评级映射为不同内部 ID。编号 `0266` 和 `266` 在本合同不同；只有明确供应商的号码规则才允许规范化。
2. 用 `process.extract` 对组内标题评分。样例明确传入 `utils.default_process` 与 `fuzz.token_set_ratio`。规范化只应用在待查标题，不覆盖合同字段。词项是候选标题的子集时可能得到 100 分，它不是身份概率。
3. 用另行取得且已核实的变体及评级过滤候选。仅当恰好命中一个内部 ID 才自动关联；没有足够佐证或仍有多个候选时保持「待核对」，不并入成交价格。样例只验证匹配与绑定的边界，生产阈值与缺失率需要用已标注数据评估。

## 如何核对

- 同一个合成标题查到裸卡基础版、裸卡图像版和 PSA 10 图像版，三个评分均为 100，但未知变体或未知评级时不得自动绑定。
- 明确「图像版＋PSA 10」只挂评级卡 ID；明确「图像版＋裸卡」挂另一个。
- 无可核实变体进入复核；合同不匹配的前导零编号不命中。库中同一人的另一个编号不会混进三个候选。

只验证真实文本匹配算法和合成目录，不包含拍照 OCR、实体卡识别、第三方价格或生产准确率。没有上传照片、读取交易或更改价格。

[RapidFuzz process 官方文档](https://rapidfuzz.github.io/RapidFuzz/Usage/process.html) · [官方 token_set_ratio 说明](https://rapidfuzz.github.io/RapidFuzz/Usage/fuzz.html#rapidfuzz.fuzz.token_set_ratio) · [RapidFuzz 3.14.7](https://github.com/rapidfuzz/RapidFuzz/tree/v3.14.7)
