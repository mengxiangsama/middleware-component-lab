# PyYAML 锚点配置：一仓临时调整不能改到另一仓

**解决什么问题？** 东西两仓用 YAML 锚点引用默认发货规则。读取后，运行时把东仓额度从 15 改为 9，同时加一条东仓专用路线；结果西仓也被改。锚点别名表示同一对象，不是每处复制一份配置。

**怎么用？** 配置在运行时尽量只读。如果每仓必须调整嵌套的额度和路线，在构建每仓运行时状态时分别深拷贝该仓规则。一次深拷贝整个配置能保护原配置，但通常保留复制图内部的共享关系，不能隔离不同仓。

## 接入和运行

1. 依赖 PyYAML 6.0.3、Python 3.9+。使用 `yaml.safe_load` 读取 [warehouses.yaml](warehouses.yaml)，使用可维护的对象层级区分共享默认与仓级运行时状态。
2. 将动态调整放在与原配置分离、每仓单独创建的对象上。不要通过浅拷贝复用里面的字典或列表。
3. 在本地验收同时读东仓、西仓、默认规则和路线，不能只看被改的东仓。

```sh
# 若虚拟环境尚未安装依赖：python3 -m pip install PyYAML==6.0.3
python3 -B labs/pyyaml-warehouse-runtime-isolation/verify.py
```

| 方式 | 修改东仓后 |
| --- | --- |
| 直接修改或仓级浅拷贝 | 东西两仓都变 9、都新增东仓路线 |
| 深拷贝整份配置 | 原配置仍 15，但复制后的两个运行时仓都变 9 |
| 每仓分别深拷贝 | 东仓 9 并有补充路线，西仓仍 15，默认也不变 |

只验证实际 PyYAML 解析、引用关系和合成规则，不涉及并发写入、配置中心或生产。参考 [YAML 1.2.2 Alias](https://yaml.org/spec/1.2.2/#3222-anchors-and-aliases) · [PyYAML 6.0.3 实现](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/composer.py) · [Python copy](https://docs.python.org/3.12/library/copy.html)。
