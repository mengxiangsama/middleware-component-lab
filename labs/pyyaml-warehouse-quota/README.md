# PyYAML 阻止重复仓库键覆盖并发配额

## 这个组件在项目中解决什么问题

发货服务从 YAML 读取每个仓库的并发额度。手工加了一行相同的东仓键，普通加载在本实验中保留后一个值，原本的 2 悄悄变成 50。对文件解析本身加入重复键检查，才能在配置映射覆盖之前发现错误。

预期是在配置发布或重载时拒绝整份坏文件，并能指出重复键的行；调用方保留上一份有效额度。

## 怎么使用

1. 准备 Python 3.9+，在虚拟环境安装 `python -m pip install -r labs/pyyaml-warehouse-quota/requirements.txt`。示例只支持 `warehouses:` 下的字符串仓库键和正整数配额。
2. 用 [StrictConfigLoader](quota.py) 继承 `yaml.SafeLoader`，在构建映射时检查每个已解析键是否重复，再装配业务类型。不要用不受限的对象构造 Loader。这个配置子集不支持别名和合并键；若需要覆盖机制，应另行定义并测试优先级。
3. 入口先获得完整的解析、校验结果，再替换活动配置。对 `on` 等在此版本可能被当作布尔值的仓库名，加引号；`true` 不接受为整数额度。生产可在日志里输出文件位置及错误，不把保密配置整份打印出来。

```sh
python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、PyYAML 6.0.3。用临时 YAML 文件解析，不修改 Helm 或生产配置。

| 场景 | 实测结果 |
| --- | --- |
| 东仓写两次，2 后接 50 | 普通 `safe_load` 得到 50；严格加载拒绝第 3 行，原来生效的 2 保留 |
| 未加引号的 `on` 与带引号的 `"on"` | 前者拒绝非字符串键，后者正常 |
| 别名、合并键、布尔配额 | 分别被拒绝 |

本例不是通用 YAML linter，也不改变其他库或 Kubernetes 的 YAML 解析策略。配置文件仍需限制来源、大小和权限。

- [PyYAML 官方文档](https://pyyaml.org/wiki/PyYAMLDocumentation) · [6.0.3 官方构造器源码](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/constructor.py) · [YAML 规范映射](https://yaml.org/spec/1.2.2/#mapping)
