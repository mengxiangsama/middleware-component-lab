# SnakeYAML Engine：不要把承运线路编号读取成数字

## 解决什么问题，怎么使用

承运接口把线路 `00123` 当作文本编号。配置里不加引号时，YAML 可以把它读成数字 123。相反，`on` 用作服务名时是合法字符串，但写在开关字段里不该被当作 true。用 SnakeYAML Engine 的 YAML 1.2 Core Schema 解析，再逐字段检验业务类型；解析成功不等于线路配置有效。

准备 JDK 21、curl 和 Maven Central 网络。在仓库根目录运行：

```sh
sh labs/snakeyaml-warehouse-route-types/verify.sh
```

脚本把 `org.snakeyaml:snakeyaml-engine:2.10` 下载到独立临时目录，用真实解析器并在退出时清理。

## 在哪里接入

1. 给配置中心或文件校验入口定义字段契约：线路是五位**文本**，服务名非空，开关为布尔值。明确指定并记录解析 Schema，避免部署之间默认规则不同。最小可用配置：

   ```yaml
   route_code: '00123'
   service: on
   enabled: true
   ```

2. 使用 `new Load(LoadSettings.builder().setSchema(new CoreSchema()).setAllowDuplicateKeys(false).build())` 读映射。验证键集合和字段类型后才生成不可变配置；不要把数字转成字符串再补零来掩盖源配置，也不要用 `Boolean.parseBoolean` 把错误拼写默认为 false。
3. 解析错误、字段重复、未知键和业务类型错误都不要发布为新路由。实际应用要记录文件或配置版本、字段位置，合理限制大小与嵌套，并让目标框架数据源的同一发布流程消费通过校验的值。

## 如何核对

| 输入 | 真实读取／业务判定 |
| --- | --- |
| 引号中的 00123，服务名 on，开关 true 或 false | 保留原线路，开关按布尔处理 |
| 不加引号的 00123 | 解析出整数 123，业务拒绝 |
| enabled: on | 在本 Schema 解析成字符串，业务拒绝 |
| 拼错字段或重复 enabled | 拒绝，不允许静默覆盖 |

这里只测试指定的 SnakeYAML Engine 和直接文件内容，不验证经典 SnakeYAML、Spring Boot 属性绑定、Nacos 或承运接口。引号或业务解析器变化需要用真实部署的 Schema 检查。

[SnakeYAML Engine 官方源码](https://bitbucket.org/snakeyaml/snakeyaml-engine/src/master/) · [2.10 LoadSettingsBuilder](https://javadoc.io/static/org.snakeyaml/snakeyaml-engine/2.10/org/snakeyaml/engine/v2/api/LoadSettingsBuilder.html)
