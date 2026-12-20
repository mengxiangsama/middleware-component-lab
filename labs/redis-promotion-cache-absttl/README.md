# Redis 活动缓存恢复：保留原截止，不要把短期展示变成永久

**解决什么问题？** 活动展示缓存剩几秒过期，临时切换 Redis 时只保留了 `DUMP` 的值。恢复方拿 `RESTORE key 0 …` 写入，结果变成永不过期，活动结束后仍显示可领取。预期是恢复后仍在原时点过期；过期快照不回填，也不动目标已有的新缓存。

**怎么使用？** 如果可以从权威活动记录重建，优先回源并应用当前活动版本。确需暂存短 TTL 缓存时，用 Redis 7.0+ 的 `PEXPIRETIME` 与 `DUMP` 同一次 Lua 调用读取，保存原绝对毫秒截止和未解码的二进制值。在目标 Redis 按服务端当前时间拒绝已过期、缺期限的快照，再用 `RESTORE … ABSTTL` 写入，且不加 `REPLACE`。这不授权领券，领券仍必须在业务服务校验当前资格和活动期限。

1. **来源取值：** [capture.lua](capture.lua) 在同个节点读值和原过期时刻。此处业务只接收原本有有效期的键；不存在与无期限都不是可恢复记录。大键不宜直接在脚本里序列化。
2. **目标回填：** [restore.lua](restore.lua) 判断绝对截止并只填空键。迁移前确认两边时钟同步、二进制格式兼容，且部署允许相应 Redis 命令。过期或目标已有数据时不写。源活动提前撤回或改版仍需权威版本校验，未过期不等于有效。
3. **核对：** 恢复前后比较两边 `PEXPIRETIME`，并在截止后确认两边都不能读到旧展示；不要用捕获时剩余 TTL 延长有效期。示例只使用隔离的回环端口，不会连接既有 Redis。

Linux x86_64，准备 C 编译器、make、curl、sha256sum、Python 3/pip。从仓库根运行：

```bash
w=$(mktemp -d)
trap 'rm -rf -- "$w"' EXIT
curl -fsSL https://download.redis.io/releases/redis-7.4.12.tar.gz -o "$w/redis.tgz"
(cd "$w"; printf '%s  redis.tgz\n' 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 | sha256sum -c - && tar -xzf redis.tgz)
make -C "$w/redis-7.4.12/src" -j4 MALLOC=libc BUILD_TLS=no OPTIMIZATION=-O1 redis-server
python3 -m pip install --no-cache-dir --target "$w/pylib" redis==5.2.1
PYTHONPATH="$w/pylib" python3 -B labs/redis-promotion-cache-absttl/verify.py "$w/redis-7.4.12/src/redis-server"
```

2026-12-20，Linux x86_64 / Redis 7.4.12 两个独立进程 / redis-py 5.2.1。坏恢复 `PEXPIRETIME=-1`，原时点过后仍读到展示；正确恢复的绝对截止与源完全相等，到期后两个实例均返回 -2。迟到恢复、缺期限拒绝，已有新值和其截止不变。两个进程位于同机，未测跨主机时钟偏差、Redis Cluster/故障转移、生产份额或实际领券。

依据：[DUMP](https://redis.io/docs/latest/commands/dump/) · [PEXPIRETIME](https://redis.io/docs/latest/commands/pexpiretime/) · [RESTORE](https://redis.io/docs/latest/commands/restore/) · [Redis 7.4.12 命令源码](https://github.com/redis/redis/blob/7.4.12/src/cluster.c)。
