# QuestDB 按发货事件时间归集迟到数据

仓库终端离线后补传发货事件时，上报顺序可能和实际发生顺序不同。用 QuestDB 保存终端记录的发货时间，可以把迟到的发货量归入原来的时间桶，按统一时间口径核对各分钟的件数。

| 组件 | 在项目里的用法 |
| --- | --- |
| 仓库终端或发货服务 | 上报发货单号、件数和事件发生时间。离线事件仍携带原始的 UTC 时间。 |
| QuestDB | 从 HTTP ILP 接收数据，以 `event_time` 为指定时间戳分区，SQL 查询按该字段排序和按分钟聚合。 |

## 接入步骤

1. 先创建表，将发货事件时间设为指定时间戳。示例使用按天分区的 WAL 表。

   ```sql
   CREATE TABLE shipment_events (
       shipment_id SYMBOL,
       units LONG,
       event_time TIMESTAMP
   ) TIMESTAMP(event_time) PARTITION BY DAY WAL;
   ```

2. 将发货事件编码成 ILP 行，用 HTTP `POST /write?precision=ns` 写入。最后一个字段是事件的 UTC Unix 纳秒，整数字段用 `i` 后缀。本例等待单次写入对 SQL 可见，再提交下一条，观察已经写入较新事件后补传较旧事件的结果。
3. 用 `ORDER BY event_time` 查看事件顺序。用 `SAMPLE BY 1m ALIGN TO CALENDAR` 按 UTC 自然分钟统计件数。

   ```sql
   SELECT event_time, sum(units) AS shipment_units
   FROM shipment_events
   SAMPLE BY 1m ALIGN TO CALENDAR
   ORDER BY event_time;
   ```

## 运行与验证

需要 JDK 25 和 Python 3。从仓库根目录运行以下命令，校验 QuestDB 10.2.0 官方发行包并提取服务运行所用的 JAR。脚本使用临时数据目录和回环 HTTP 端口，退出时关闭服务并清理临时文件。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  dist=questdb-10.2.0-no-jre-bin
  asset="$dist.tar.gz"
  release=https://github.com/questdb/questdb/releases/download/10.2.0

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' 04998781fbdf3fb96f1112e3fbe8fd22843f490bca46ab6ce2b351c482235498 "$asset" |
      shasum -a 256 -c
    tar -xzf "$asset" --strip-components 1 "$dist/questdb.jar"
  )
  python3 labs/questdb-shipment-event-time/verify.py "$runtime_dir/questdb.jar"
)
```

测试使用 macOS ARM64 上的 OpenJDK 25。四次独立 HTTP 写入的顺序是 `103、102、104、101`，写入后查询确认事件时间顺序为 `101、102、103、104`，并核对每条记录的时间和件数。两个迟到的事件都进入原来的 `10:00` 分钟。

```text
table designated timestamp=event_time, partition=DAY, WAL=true
HTTP ILP committed and SQL-visible: shipment-103 2026-01-08T10:01:20Z units=20
HTTP ILP committed and SQL-visible: shipment-102 2026-01-08T10:00:40Z units=7
HTTP ILP committed and SQL-visible: shipment-104 2026-01-08T10:01:55Z units=18
HTTP ILP committed and SQL-visible: shipment-101 2026-01-08T10:00:05Z units=11
SQL event-time order: shipment-101, shipment-102, shipment-103, shipment-104
UTC minute 2026-01-08T10:00:00+00:00 units=18
UTC minute 2026-01-08T10:01:00+00:00 units=38
```

## 官方资料

- [QuestDB 10.2.0 发行文件](https://github.com/questdb/questdb/releases/tag/10.2.0)
- [QuestDB 指定时间戳](https://questdb.com/docs/concepts/designated-timestamp/)
- [QuestDB InfluxDB Line Protocol](https://questdb.com/docs/connect/compatibility/ilp/overview/)
- [QuestDB SAMPLE BY 聚合](https://questdb.com/docs/query/sql/sample-by/)
- [QuestDB SQL HTTP API](https://questdb.com/docs/connect/compatibility/rest-api/)
