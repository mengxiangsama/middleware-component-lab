# Hibernate Validator + Jakarta Validation 运单参数分组校验

## 项目中解决什么问题

创建运单时需要电话和完整收货地址。客服修改运单时，可能只补一个邮编，接口仍需要校验实际提交的电话和邮编。同一份 Java DTO 可以用不同的 Jakarta Validation 分组表达这两种规则，由 Hibernate Validator 执行检查。

## 怎么一起用

1. 引入 Maven 依赖 `org.hibernate.validator:hibernate-validator:9.2.0.Final`。独立 JVM 示例使用 `org.glassfish.expressly:expressly:6.0.0` 提供默认校验消息所需的 EL。
2. 创建入口调用 `validator.validate(request, OnCreate.class)`，部分修改入口调用 `validator.validate(request, OnPatch.class)`。把电话格式约束标记在两个分组，只给创建组加必填约束。
3. 在地址字段上用 `@Valid` 触发级联，再用两个 `@ConvertGroup` 把运单的创建或修改分组转换为对应的地址分组。创建校验街道和邮编必填，修改校验实际提供的邮编。
4. 从 `ConstraintViolation` 读取诸如 `address.zipCode` 的字段路径和约束类型，交给接口组织错误返回。

示例把五位邮编保存在字符串中，以保留 `02139` 的前导零。电话采用 `+` 后接 8 到 15 位数字且首位非零的示例格式。DTO 校验覆盖必填和格式，运单是否允许修改由业务状态判断。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/hibernate-validator-shipment-request/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、Hibernate Validator 9.2.0.Final 实测通过 4 个测试。

| 请求 | 校验结果 |
| --- | --- |
| 创建时省略电话和地址 | `phone @NotBlank`、`address @NotNull` |
| 创建时地址省略街道和邮编 | `address.street @NotBlank`、`address.zipCode @NotBlank` |
| 修改时提交无效电话和邮编 | `phone @Pattern`、`address.zipCode @Pattern` |
| 修改时省略全部字段，或只填写合法邮编 `02139` | 通过 |

参阅 [Hibernate Validator 9.2 发布说明](https://hibernate.org/validator/releases/9.2/)、[Hibernate Validator 9.2 分组与级联校验](https://docs.hibernate.org/validator/9.2/reference/en-US/html_single/) 和 [Jakarta Validation 3.1 规范](https://jakarta.ee/specifications/bean-validation/3.1/)。
