# RapidFuzz 球星卡标题匹配与成交归属

**解决什么业务问题？** 同一球员、系列和编号可能有基础版、图像版、裸卡和评级卡。标题满分可能同时命中三张卡。更隐蔽的是两条目录记录的所有身份字段都相同，一条因标题为异名只得 8.511 分，筛过 75 分后看起来只剩一个 ID。

**建议怎么使用？** 在行情导入时用 RapidFuzz 整理候选。对必须核验卖家标题的渠道，只有完整目录中结构化身份唯一，且该 ID 本身过线，才自动关联。已有经核实的一对一来源映射时可直接按映射处理，省去标题校验和误拒风险。[同评级涨跌场景与替代方案](../../docs/scenarios/card-grade-return.md#catalog-identity)

<a id="catalog-identity"></a>

## 接入位置

1. 按来源和版本从权威目录加载完整记录，向 [build_catalog](verify.py) 传入 `(内部 ID, CatalogCard)` 行序列。建表前不要先用字典覆盖重复 ID。空身份字段、数字编号和重复 ID 使建表失败，调用方应暂停交付并核查。已建快照为只读，核准新版本后显式切换，不能将多次查询结果拼成一版。
2. 给 `resolve` 传可信的年季、系列、球员和文本编号组成的 `ListingIdentity`，以及卖家标题、已核实的变体和评级。`0266` 和 `266` 分组不同。评级字段应含评级机构和等级，裸卡要有明确的 `raw` 标记。不要从相似标题猜这些字段。
3. 在同一组内用 `process.extract`、`utils.default_process`、`fuzz.token_set_ratio` 排序。示例阈值 75，`limit=None` 仍会过滤低分项。用完整组检查变体和评级的唯一性，再核对唯一 ID 是否也在候选中。仅规范化标题。子集也可能得 100 分，分数不表示身份概率。
4. 无过线候选返回 `unmatched`。有候选但缺标签、存在歧义或唯一 ID 自己未过线时返回 `review`。两者都不出价。`linked` 仅确定内部归属，还需上游确认是真实成交。

使用本目录的合成目录和已核实字段，给图像版 PSA 10 增加一个异名 ID 复现冲突。

```python
from dataclasses import replace
from verify import CATALOG, FAMILY, TITLE, build_catalog, resolve

alias = replace(CATALOG["card-image-psa10"], title="旧版图鉴 异图 金标")
snapshot = build_catalog([*CATALOG.items(), ("legacy", alias)])
print(resolve(FAMILY, TITLE, "image", "PSA10", catalog=snapshot))  # ('review', None)
print(resolve(FAMILY, TITLE, "image", "PSA10", catalog=CATALOG))   # ('linked', 'card-image-psa10')
```

## 跑一次完整行情页

Python 3.11+、pip 和 [RapidFuzz 3.14.7](requirements.txt) 可用的 wheel。加 `--page` 需本机 Go 1.23+。在仓库根运行，脚本临时安装依赖，联调时还会编译已有 [Go 行情入口](../go-card-feed-intake/cmd/grade-page/main.go)，结束后删除本次安装和临时二进制。

```sh
sh labs/rapidfuzz-card-catalog-gate/verify.sh
sh labs/rapidfuzz-card-catalog-gate/verify.sh --page
PYTHONOPTIMIZE=1 sh labs/rapidfuzz-card-catalog-gate/verify.sh --page
```

[行情页断言](verify_page.py)在随机回环端口提供合成 JSON。Go 依照样例合同区分成交和挂牌，核对时间和金额，未知状态整页拒绝。Python 的 `stage_sales` 只接该程序成功返回的结果。标题及结构化标签来自单独核准的同源事件表，按原文成交号对齐，`007` 与 `7` 不能合并。标签表特意反序。要求整页交付时，一笔成交缺少证据就返回问题列表和空明细，挂牌不生成成交行。

遇到冲突先交由目录方核查，示例用两份合成快照模拟裁决前后。相同事件、标签和目录重放得到相同的内存结果。需要并发落库时，还要按来源和稳定事件号做幂等登记，核对冲突和发布版本。另见[多页入库实测](../../docs/scenarios/card-grade-return.md#page-replay)，其中的数据库映射须单独配置，不能直接将这里的字符串 ID 当作该表主键。

## 结果与证据

2026-12-21，macOS 26.5 arm64、CPython 3.13.7、RapidFuzz 3.14.7、Go 1.24.2。本机从 [PyPI](https://pypi.org/pypi/RapidFuzz/3.14.7/json) 获取匹配的 arm64 wheel 并核对 SHA-256，使用 `PIP_NO_INDEX=1` 与指向本次 wheel 目录的 `PIP_FIND_LINKS` 运行脚本。普通和优化模式都通过，原 Go 模块 `go test -count=1 -v ./...` 也通过。

- 旧函数仅检查过线候选。第二 ID 得 8.511 或 30.769 分时均误绑主 ID，改成同标题 100 分才要求复核。[新断言](verify_identity.py)覆盖 4 种异名与 5 条记录的 120 种顺序，所有组合均保持评级卡待核对，裸卡正常关联。另验唯一评级卡不能借用裸卡的高分、重复 ID 拒绝和旧快照重查。
- 加 `--page` 后核对以下输出。两笔成交和一笔挂牌中，第二笔成交有歧义时不交付任何明细。目录核准后，1.2345 与 9.8765 按万分之一单位分别保留为 12345、98765。状态不明的额外事件使 Go 拒绝整页。

```text
alias=8.511 qualified=1 exact=2 result=review
orders_and_titles=480 graded=review raw=linked
pinned=review corrected=linked:card-image-psa10
page sales=2 listing=1 conflict=7 staged=0 missing_tags_staged=0
corrected 007=raw:12345 7=PSA10:98765 replay=same unknown_status=no_page
```

历史验证保留 2026-12-05 的 Debian 13 x86_64、CPython 3.12.16、RapidFuzz 3.14.7 三个满分候选、前导零、变体和评级核对范围。此次新增低分冲突及 Go 回环到 Python 的内存明细联调。未验证照片识别、真伪鉴定、真实评级或交易、目录完整性来源、旧版本并发切换、MySQL 写入及生产匹配准确率。

[官方示例](https://raw.githubusercontent.com/rapidfuzz/RapidFuzz/v3.14.7/README.md) · [提取与阈值实现](https://raw.githubusercontent.com/rapidfuzz/RapidFuzz/v3.14.7/src/rapidfuzz/process_py.py) · [词集评分文档](https://raw.githubusercontent.com/rapidfuzz/RapidFuzz/v3.14.7/src/rapidfuzz/fuzz_py.py) · [官方测试](https://raw.githubusercontent.com/rapidfuzz/RapidFuzz/v3.14.7/tests/test_process.py) · [Go HTTP 文档](https://pkg.go.dev/net/http@go1.24.2) · [回环测试示例](https://raw.githubusercontent.com/golang/go/go1.24.2/src/net/http/httptest/example_test.go)
