# Python packaging：自动挑仓库规则包时，只升级到同一补丁线的稳定版本

## 这个组件在项目中解决什么问题

拣货导入程序已经适配规则包 1.4.2，能自动升级 1.4 的稳定补丁，但还没验证 1.5 和候选版。按字符串排序会认为 1.4.9 比 1.4.10 新；写成 `~=1.4` 又会把 1.5.0 放进来。需要先按版本规则过滤，再挑最高版本；没有合格包就保留生效版本。

## 怎么使用

1. 用 [示例](verify.py) 的 `packaging.version.Version` 解析制品版本，隔离并报告无效名字。适用的是 Python PEP 440，不把这套规则套到所有 Maven 或 SemVer 项目。
2. 用 `SpecifierSet("~=1.4.2")` 表示至少 1.4.2 且版本前缀仍为 1.4；显式 `contains(candidate, prereleases=False)` 保证不自动放行候选版。例中系统只接受有审核清单的上游版本，所以还拒绝带本地标签的包；仅靠版本范围不会排除这种标签。生产还需要审核可信源、摘要和其它兼容约束，不能看到名字就安装。
3. 在合格结果上比较 Version 对象。一个都不合格则不触碰正在用的版本；如果已有版本更新，也不要因为列表暂缺已装制品就自动降级。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/packaging-warehouse-patch-selection/requirements.txt
.venv/bin/python -B labs/packaging-warehouse-patch-selection/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / packaging 26.4 实跑：字符串误选 1.4.9；按规则从混合名单选中 1.4.10，过滤候选 1.4.11rc1、本地标记与 1.5.0；只有上述三种时保持正在用的 1.4.9。只验证本地版本判定，不模拟 pip 解析全部依赖，不安装或升级任何示例规则制品。

[PyPA compatible release](https://packaging.python.org/en/latest/specifications/version-specifiers/#compatible-release) · [Packaging Specifiers](https://packaging.pypa.io/en/stable/specifiers.html) · [官方实现](https://github.com/pypa/packaging/blob/main/src/packaging/specifiers.py)
