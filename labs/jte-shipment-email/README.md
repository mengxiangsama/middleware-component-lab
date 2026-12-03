# jte + Maven 编译发货通知的 HTML 模板

## 项目中解决什么问题

发货通知邮件需要插入运单号、包裹数量和收件人。jte 把 HTML 模板转换为 Java 源码，让模板在 Maven 构建时和业务模型一起接受类型检查。邮件中的收件人字段按所在的 HTML 文本或属性上下文转义。

## 怎么一起用

1. 引入 `gg.jte:jte-runtime:3.2.5`，在 Maven 中配置同版本的 `jte-maven-plugin`。给插件设置 `contentType=Html`，将 `generate` 绑定到 `generate-sources`。
2. 在 `src/main/jte/shipment-ready.jte` 用 `@param ShipmentNotice notice` 声明入参。生成的 Java 文件位于 `target/generated-sources/jte`，由 Maven 编译器和项目源码一起编译。
3. 初始化 `TemplateEngine.createPrecompiled(ContentType.Html)`。发货服务把数据组装成 `ShipmentNotice`，调用 `ShipmentEmailRenderer.render(notice)`，把生成的 HTML 正文交给邮件发送组件。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/jte-shipment-email/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、jte 3.2.5 实测，编译后的模板渲染出运单 42 和包裹数 2。合成收件人字段里的 `&`、角括号在正文中转义，属性中的双引号编码为 `&#34;`。

类型检查对照在临时检出中把 `notice.parcelCount()` 改为 `notice.parcelCount().toUpperCase()`，重新运行同一命令。Java 编译器拒绝对 `int` 调用方法，在邮件渲染前就报错。

参阅 [jte 3.2.5 发布说明](https://github.com/casid/jte/releases/tag/3.2.5)、[Maven 插件](https://jte.gg/maven-plugin/) 和 [HTML 转义说明](https://jte.gg/html-rendering/)。
