# pip：离线安装仓库规则包时校验批准的构建产物

## 这个组件在项目中解决什么问题

仓库 Worker 更新时从发布目录离线安装规则包。两个构建包的名字、版本和 wheel 文件名可以完全相同，里面的默认仓库却不同。只锁版本不会检查这些字节是否是审查过的那份。pip 的 `--require-hashes` 可把不符合预期摘要的分发包拒在安装前。

## 怎么使用

1. 发布端确认已批准的文件，从可信发行目录采集 SHA-256（例如命令 `python -m pip hash 路径.whl`），把版本和摘要一起提交到受审查的 requirements。不要拿未知来源的下载文件自行更新摘要，再声称它已通过检查。
2. 部署环境使用 `--require-hashes` 和受控来源。离线安装可以明确指定 `--no-index --find-links`。所需传递依赖也要完整锁版本与摘要；不同平台与 Python 版本需要的多个批准 wheel，可以给同一条依赖列出各自允许的摘要。
3. 失败时保留现有运行环境，核对锁文件和分发目录，不回退成只锁版本。摘要约束的是批准的文件内容，不证明来源和授权，发布身份仍需由可信存储、签名或发布流程建立。

在真实项目中向新虚拟环境安装的命令示意：

```sh
.venv/bin/python -m pip install --require-hashes --no-index --find-links ./wheelhouse -r requirements.lock
```

从仓库根目录自动运行实验，需 Python 3 与 pip，不访问网络：

```sh
python3 -B labs/pip-wheel-hash-warehouse-rules/verify.py
```

| 相同版本、相同文件名的两份本地 wheel | 实测 |
| --- | --- |
| 只锁版本，目录里是另一份包 | 安装成功，实际导入得到 HZ-B |
| 锁定 HZ-A 的 SHA-256，目录里仍是 HZ-B | pip 报摘要不符，目标目录未安装该模块 |
| 锁定 HZ-A，目录里也为 HZ-A | 安装成功，实际导入 HZ-A |

Debian 13 x86_64、CPython 3.12.16、pip 26.2.2。两份 wheel 是可控实验产物，目标目录独立，不改虚拟环境或共享包缓存。未验证生产分发、签名或跨平台轮包生成。

参考：[pip 官方安全安装文档](https://pip.pypa.io/en/stable/topics/secure-installs/) · [PyPA Wheel 格式规范](https://packaging.python.org/en/latest/specifications/binary-distribution-format/) · [pip 摘要验证上游测试](https://github.com/pypa/pip/blob/main/tests/functional/test_hashes.py)
