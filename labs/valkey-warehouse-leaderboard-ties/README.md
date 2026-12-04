# Valkey Sorted Set 按业务规则处理仓库排行榜并列

## 这个组件在项目中解决什么问题

仓库按处理完成积分排名。Valkey 有序集合的分数相同时，名次按成员字符串的字典序决定；如果产品规则要求数字 ID 排序，或者第 K 名有多少同分成员就全部显示，直接取排行榜前 K 条不一定正确。

Valkey 负责找分数边界，Python 负责按定义的业务顺序展示。示例分别核对严格 K 名和包含末位并列两种规则，不把观点当作计分规则。

## 怎么使用

1. 准备 Valkey 8.1.12 的 `valkey-server` 和 `valkey-cli`，以及 Python 3.9+。使用有序集合保存「仓库或参赛者 ID → 分数」。按业务先决定是否包含并列；本例明确选择同分时数字 ID 降序，分数用不超过精确整数范围的整数。
2. 用 [cutoff.lua](cutoff.lua) 的 `EVAL_RO` 在同次执行读第 K 名的分数，再选出所有不低于该分数的成员。少于 K 条时返回全量。避免两次独立请求间数据变化后形成混合结果。
3. 应用将成员 ID 按数字比较（保留原始 ID 的字符串形式），本例 Python 按分数和数字 ID 降序排列，然后按产品要求截取，或全部展示并列。若并列人很多，读脚本仍需限制榜单规模；不要在大榜单上无界拉取。

```sh
python3 -B labs/valkey-warehouse-leaderboard-ties/verify.py \
  /path/to/valkey-server /path/to/valkey-cli
```

## 怎么核对结果

Debian 13 x86_64 云电脑、GCC 14.2.0、Python 3.12.16、Valkey 8.1.12。 [验收](verify.py) 启动并仅连接本机临时 TCP 实例，核对该进程身份后才写实验榜单。使用官方 tag 从源码运行 `make -j3 MALLOC=libc BUILD_TLS=no OPT=-O2 valkey-server valkey-cli` 构建。

| 输入 | 实测 |
| --- | --- |
| ID 1 得 100 分；9、10、11 得 90 分；12 得 80 分 | 默认倒序前 2 为 1、9 |
| 同一榜单按业务数字顺序只取 2 | 1、11 |
| 第 2 名同分全部展示 | 1、11、10、9 |
| 不满 K 或榜单为空 | 分别返回全量或空列表 |

未验证生产排名政策、大规模并列或 Redis 托管兼容性。若单位不是整数，需另行约定分数精度和同分比较。

- [Valkey ZRANGE 官方手册](https://valkey.io/commands/zrange/) · [EVAL_RO](https://valkey.io/commands/eval_ro/) · [Valkey 8.1.12 源码](https://github.com/valkey-io/valkey/tree/8.1.12)
