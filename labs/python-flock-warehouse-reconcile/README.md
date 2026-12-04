# Linux flock 防止同台机器上的仓库对账重叠

## 这个组件在项目中解决什么问题

仓库定时对账还没跑完，手动补跑又启动了。两边若同时写一份报表，会产生重复或覆盖。Linux `flock` 给同一台机器上遵守协议的进程一个排他锁。预期是第二次启动立即得到「忙」，不写输出；第一个进程退出或崩溃后，下一次可取得锁。

## 怎么使用

1. 准备带 `fcntl` 的 Linux 和 Python 3；不装额外库。给每个仓库任务配置一个权限受控、位于本机文件系统的固定锁路径，所有入口共享它。文件可以一直存在，活跃状态取决于锁，而不是文件是否存在。
2. 在 [入口](reconcile.py) 打开该文件并调用 `fcntl.flock(fd, LOCK_EX | LOCK_NB)`。拿不到就根据业务记录跳过或稍后重试；示例退出码为 75，不写业务文件。
3. 把实际读取、处理和交付放在持有文件描述符的区间。完成便关闭描述符，不要删除再创建锁文件，否则各进程可能锁住不同对象。若派生其他进程，不要让它们意外继承或长期持有锁。这个机制不提供跨 Pod 协调，也不提供已提交中间状态的业务幂等。

```sh
python3 -B labs/python-flock-warehouse-reconcile/verify.py
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、Linux 本地 tmpfs。 [验证脚本](verify.py) 真正启动独立 Python 进程，等锁持有者就绪后才让第二个进程尝试。

| 场景 | 实测 |
| --- | --- |
| 持有者还在运行 | 第二个进程返回 75，业务文件未生成 |
| 持有者正常退出 | 不删除锁文件，下一次取得同一 inode 的锁，写出一条 120 分对账记录 |
| 持有者被强制终止（只针对测试进程） | 同一 inode 的锁被释放，下一次同样只写一条 |

只验证本机多个参与者，不假定 NFS、挂载卷或 Windows 的行为一致。多个不同节点执行同一对账时，应验证所用共享锁及结果幂等机制。

- [Python fcntl 官方说明](https://docs.python.org/3.12/library/fcntl.html#fcntl.flock) · [CPython fcntl 测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_fcntl.py) · [Linux flock 手册](https://man7.org/linux/man-pages/man2/flock.2.html)
