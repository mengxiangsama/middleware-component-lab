# util-linux flock：对账结束后，别让无关子进程继续占锁

**解决什么问题？** 仓库对账已经写出 8 件的结果并退出，但并行启动的通知助手还在运行。没做隔离时，它继承了锁的文件描述符，下一次对账仍拿不到锁。

**怎么用？** 单机同一路径使用 util-linux `flock --close lock-file command`。由 flock 的父进程在**前台对账命令存活期间**持锁，不把锁文件描述符交给命令及其子进程。前提是后台助手确实不会再读写必须由这把锁保护的状态；否则应等待它结束，不能提前排掉它的锁。

## 最小接入

1. 为对账作业挑选稳定、专用、同机的锁路径。创建路径后各调用都用同一个文件；不要通过删除正在使用的锁文件来「解锁」。
2. 将全部受保护的读取、核对和状态写入放进前台脚本。只有不读写受保护资源的独立通知任务才适合在之后继续运行。
3. 需要非阻塞时用显式状态码区分没有获得锁与业务脚本失败，例如 `flock -n -E 75 --close /path/to/reconcile.lock /path/to/reconcile.sh`。不把 `--close` 与 `--no-fork` 搭配。

## 运行和验证

Linux、util-linux flock、Python 3.9+。实验只创建临时锁和两种独立进程组：

```sh
python3 -B labs/flock-reconcile-child-inheritance/verify.py
```

| 时点 | 缺省继承 | 使用 --close |
| --- | --- | --- |
| 前台仍在对账 | 75，被挡住 | 75，被挡住 |
| 前台已写出正确的 8 件，后台助手仍在 | 75，锁仍被继承 | 0，下一次可取得锁 |
| 助手退出后 | 0 | 0 |

退出码 75 是本例显式指定的冲突码。实际只验证 Linux 同主机文件锁和合成作业，不覆盖 NFS、分布式调度或真实通知。参考 [util-linux flock 2.41.5 手册](https://github.com/util-linux/util-linux/blob/v2.41.5/sys-utils/flock.1.adoc) · [源代码](https://github.com/util-linux/util-linux/blob/v2.41.5/sys-utils/flock.c)。
