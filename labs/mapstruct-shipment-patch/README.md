# MapStruct + Java 运单 PATCH 字段更新

## 项目中解决什么问题

客服修改一张待发运单的收货地址时，客户端只提交地址。原联系电话要保留，运单编号、仓库和状态也要保留。MapStruct 在 Java 编译时生成更新代码，把入参中明确允许且有值的字段写入已加载的运单对象。

## 怎么一起用

1. 加入 Maven 依赖 `org.mapstruct:mapstruct:1.6.3`，在 Maven 编译器的 `annotationProcessorPaths` 配同版本的 `mapstruct-processor`。
2. 用 `@MappingTarget` 接收已加载的运单对象。配置 `@BeanMapping(ignoreByDefault = true, nullValuePropertyMappingStrategy = IGNORE)`，再用两个 `@Mapping` 明确允许更新 `deliveryAddress` 和 `contactPhone`。
3. 运单服务从请求路径获取编号，按权限加载目标运单，校验业务状态和入参后调用 `mapper.update(patch, shipment)`，再保存更新。本实验直接调用生成的 Mapper。

示例的入参模拟一个带有 `shipmentId`、`warehouseId`、`status` 同名字段的旧 DTO。这些字段即使有值，也不在 Mapper 的允许列表中。

### 省略字段与主动清空

本示例把每个可更新字段表示为可空的 `String`。接口如果把省略字段和显式 JSON `null` 都绑定成 Java `null`，`IGNORE` 会在两种情况下都保留原值。业务需要主动清空时，入参应保留字段是否出现的信息，再定义对显式 `null` 的清空或校验规则。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/mapstruct-shipment-patch/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、MapStruct 1.6.3 实测通过两项断言用例。Maven 编译阶段在本示例的 `target/generated-sources/annotations` 生成 `ShipmentPatchMapperImpl.java`。

| 请求内容 | 更新后的运单 |
| --- | --- |
| 地址改为 `Updated address`，省略电话，并传入其他运单编号、仓库和状态 | 地址更新，电话仍是 `555-0101`，运单编号仍是 `SHP-42`，仓库和状态仍是 `east`、`PACKING` |
| 电话改为 `555-0202`，省略地址 | 电话更新，地址仍是 `Original address` |

参阅 [MapStruct 1.6.3 参考文档](https://mapstruct.org/documentation/1.6/reference/html/) 和 [官方发布说明](https://github.com/mapstruct/mapstruct/releases/tag/1.6.3)。
