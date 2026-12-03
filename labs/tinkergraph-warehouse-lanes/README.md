# TinkerGraph + Gremlin 查询可用仓配线路

仓库准备发货时，要确认当前能否在限定的中转次数内把货送到门店。可以把仓库、中转站和门店建成顶点，把可行驶的方向建成有向边。TinkerGraph 在 JVM 内保存关系和状态，Gremlin 逐跳检查边是否启用，并返回实际经过的站点。

## 怎样接入

1. 引入 `org.apache.tinkerpop:tinkergraph-gremlin:3.8.3`，用 `TinkerGraph.open()` 创建内存图。为每个仓库、中转站和门店配置唯一 ID，以 `lane` 边记录起点、终点和 `enabled` 属性。门店和仓库之间允许双向通行时，需要分别维护两条边。
2. 调用 [线路查询](src/main/java/io/github/middlewarelab/gremlin/WarehouseLanes.java) 的 `findEnabledRoutes(traversal, origin, destination)`。`outE("lane").has("enabled", true).inV()` 沿启用的出边走一跳，`simplePath()` 避免在同一路径重复经过站点。
3. `repeat` 最多执行两跳，`emit` 保留提前抵达的路径，最后只返回终点匹配的路径。订单服务可用非空结果确认存在可发路线。每条路径保留完整的站点顺序，可作为下一步线路评分的候选。

## 运行验证

使用 JDK 17 在仓库根目录运行。测试内创建由 6 个顶点、6 条边组成的内存图，无需启动 Gremlin Server。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/tinkergraph-warehouse-lanes/pom.xml clean test
```

| 查询方向 | 实测结果 |
| --- | --- |
| 东仓 `WH-EAST` → `STORE-OPEN` | 2 条可发线路，分别是直达和经 `HUB-NORTH` 中转 |
| 东仓 → `STORE-BLOCKED` | 空列表，通往该店的边已停用 |
| `STORE-OPEN` → 东仓 | 空列表，图中只配置了往门店方向的边 |
| 东仓 → `STORE-FAR` | 空列表，经两座中转站共需 3 跳，超出查询上限 |

## 官方资料

- [Apache TinkerPop 版本及 Java 支持](https://tinkerpop.apache.org/download.html) · [嵌入式 Gremlin](https://tinkerpop.apache.org/docs/3.8.3/reference/#connecting-embedded)
- [Repeat、Times 和 Emit](https://tinkerpop.apache.org/docs/3.8.3/reference/#repeat-step) · [SimplePath](https://tinkerpop.apache.org/docs/3.8.3/reference/#simplepath-step)
