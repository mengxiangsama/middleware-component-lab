# Python subprocess 给发货导出子进程设置时间预算

## 这个组件在项目中解决什么问题

报表任务调用一个导出程序，程序还能启动助手进程。超时只杀直接子进程，助手可能继续运行；若半成品已经写到交付位置，也可能被下游当作完整报表。Python `subprocess` 在 Linux 为导出任务创建独立会话，超时时给这个任务自己的进程组发信号。只有命令成功退出才发布临时输出。

## 怎么使用

1. 准备 Linux 和带 `subprocess` 的 Python 3.9+，不装额外依赖。用参数列表启动**可信且受控**的导出程序，不经 shell。 `start_new_session=True` 将这次导出及配合的子进程放在自己的会话；只针对由这次启动的组发信号。
2. [包装入口](bounded_export.py) 用 `communicate(timeout=...)` 等结束；超时向该进程组发 TERM，给它短暂收尾机会，再按需发 KILL。测试只验证了 TERM 路径。真实系统应限制或重定向输出，以免 `communicate` 把过量日志读进内存。
3. 让导出程序写同一文件系统的临时路径，成功后才 `os.replace` 到正式路径；异常或超时清理这轮的临时文件。示例由单作业持有目标文件，不依赖此方案处理程序主动脱离进程组、跨主机任务或重启恢复。

```sh
python3 -B -m unittest discover -s labs/python-subprocess-export-timeout -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16。 [测试](test_bounded_export.py) 使用真实进程及私有临时目录。

| 场景 | 结果 |
| --- | --- |
| 完成并返回 0 | 发布含 S-101、120 分的 CSV |
| 返回 3 | 不发布、无临时输出 |
| 超过 1 秒且已启动助手 | 助手收到 TERM 并写测试标记，直接子进程回收助手，旧报表仍原样，临时输出删除 |

只验证 Linux 同组助手、终止和文件结果；Windows 不能照搬。 `os.replace` 表示路径上的完整文件切换，不是断电持久性保证。

- [Python subprocess 文档与超时示例](https://docs.python.org/3.12/library/subprocess.html) · [CPython 回归测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_subprocess.py) · [os.killpg](https://docs.python.org/3.12/library/os.html#os.killpg)
