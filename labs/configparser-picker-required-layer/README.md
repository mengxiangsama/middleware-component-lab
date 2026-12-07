# Python configparser：仓区必填配置找不到时，不静默恢复默认配额

## 这个组件在项目中解决什么问题

全局拣货上限是 80 件，东仓受设备限制必须配置 12 件。挂载短时丢失或文件漏写本仓的配额时，多文件 `ConfigParser.read()` 仍可能成功读到默认文件，东仓因此误接超限任务；用同一个解析器热更新时，语法错误也可能已改到部分内存状态。需要在发布新快照前先读全、再校验；失败继续使用上次有效配额。

## 怎么使用

1. 用 Python 3.12 标准库。给 [示例读取函数](verify.py) 按默认→仓区的顺序传入必读配置。每层用文件 `open` 后 `read_file`，明确文件存在与可读的要求。两层分开读取，确保东仓必须自己写配额，不能从基线继承；此配置约定还禁止用 INI 的 `[DEFAULT]` 继承。真正可选的文件才用 `read` 并核对返回路径。
2. 每次重载构造新的解析器，按规范通过 `getint` 和业务范围检查。仅在整个加载成功后才替换正在使用的已解析配额。示例配置不使用变量插值，所以传 `interpolation=None`。
3. 运行中保留旧配置并告警，不等于启动时也可以继续。没有上一次合法配置时应拒绝接单。实际多线程应用应让读者只读取一次发布的不可变快照，并另外处理文件版本与多文件原子更新。

```sh
python3 -B labs/configparser-picker-required-layer/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 实测：东仓 12；普通 `read` 缺东仓文件或缺本仓配额字段都退到 80，读错误语法抛异常后已改到 40；严格加载拒绝缺文件、坏语法、越界 0、缺字段和 `[DEFAULT]` 继承，实际配额五次保持 12；修复后才切到 18。只验证同进程配置语义，不验证多线程同步、挂载替换或真实调度。所有临时 INI 自动删除。

[Python 3.12 configparser](https://docs.python.org/3.12/library/configparser.html) · [CPython 官方实现](https://github.com/python/cpython/blob/3.12/Lib/configparser.py)
