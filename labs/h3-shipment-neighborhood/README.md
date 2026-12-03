# H3 按六边形网格归组仓库配送点

同一仓库有多笔待配送订单时，可以先按 H3 网格给收货坐标分桶，再取仓库所在格及周边网格中的订单作为合单候选。配送规则有距离上限时，对候选逐单计算球面距离，保留符合范围的收货点。

| 组件 | 在项目里的用法 |
| --- | --- |
| 订单服务或派单程序 | 提供运单号与收货经纬度，按网格保存或汇总待配送运单。 |
| H3 Python | 用 `latlng_to_cell` 计算网格 ID，用 `grid_disk` 取得中心格和相邻格。 |
| 配送距离规则 | 对候选的原始坐标调用 `great_circle_distance`，按公里筛选并排序。 |

## 接入步骤

1. 用纬度、经度顺序传入坐标。本例固定分辨率 8，将每笔待配送运单放进对应的 H3 网格桶。[归组与筛选代码](shipment_cells.py)
2. 用同一分辨率计算仓库所在格，调用 `grid_disk(仓库网格, 1)`，取中心格及一圈邻格的运单。
3. 取运单的原始坐标与仓库坐标计算球面距离。本例保留距离不超过 0.65 公里的候选，并按距离从近到远排列。网格圈数决定候选覆盖范围，调整业务半径时需要核对候选网格的覆盖边界。

## 运行与验证

从仓库根目录运行。示例使用 Python 3.13、H3 Python 4.5.1 和 H3 Core 4.5.0。依赖下载安装到临时虚拟环境，脚本读取五个合成坐标。

```sh
(
  set -eu
  venv_dir=$(mktemp -d)
  trap 'find "$venv_dir" -depth -delete' EXIT
  python3 -m venv "$venv_dir"
  "$venv_dir/bin/python" -m pip install --no-cache-dir -r labs/h3-shipment-neighborhood/requirements.txt
  "$venv_dir/bin/python" -B labs/h3-shipment-neighborhood/verify.py
)
```

实测五笔运单落入四个格，仓库所在格有两笔。一圈候选包括 `shipment-101` 至 `shipment-104`。`shipment-104` 的球面距离是 1.013 公里，从候选中筛除。`shipment-105` 位于候选网格之外。

| 实际入选运单 | 球面距离（公里） |
| --- | ---: |
| shipment-101 | 0.131 |
| shipment-102 | 0.250 |
| shipment-103 | 0.598 |

## 官方资料

- [H3 Python v4.5.1 发布说明](https://github.com/uber/h3-py/releases/tag/v4.5.1)
- [H3 坐标索引](https://h3geo.org/docs/api/indexing/#latlngtocell)
- [H3 网格遍历](https://h3geo.org/docs/api/traversal/#griddisk)
- [H3 球面距离](https://h3geo.org/docs/api/misc/#greatcircledistancekm)
