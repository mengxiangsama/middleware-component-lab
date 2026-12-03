# Apache Tika + Java 发货凭证的上传格式检查

## 项目中解决什么问题

发货服务只接收 PNG 凭证。客户端可以修改文件名和 HTTP `Content-Type`。如果接口直接按这些声明准入，一段普通的 HTML 也会以 `proof.png` 的名字进入附件存储。入口先用 Apache Tika 按内容识别 MIME 类型，再执行发货服务的格式规则。

## 怎么一起用

1. 引入 Maven 依赖 `org.apache.tika:tika-core:4.2.0`。请求处理方从上传文件的起点打开 `TikaInputStream`，并负责在使用完成后关闭它。
2. 调用 `MimeTypes.getDefaultMimeTypes().detect(upload, new Metadata(), new ParseContext())`。本例传入空的 `Metadata`，文件名和请求声明的 MIME 都不会作为类型识别提示。
3. 业务只允许识别结果为 `image/png`，并要求原文件名以 `.png` 结尾，后缀大小写均可。拒绝时可以根据 `CONTENT_TYPE_NOT_ALLOWED` 或 `FILENAME_MISMATCH` 回报具体问题。
4. 如果准入通过，调用方可以继续从原位置读取同一个流，供保存等后续步骤使用。示例断言探测后仍能读取完整原始字节。

Tika 按内容特征识别格式。图片能否完整解码由独立的图片验证步骤确认。实验在 JVM 内使用 JDK ImageIO 生成 PNG，同时使用一小段静态 HTML 验证内容与文件名的区别。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/tika-upload-content-type/pom.xml clean test
```

macOS ARM64、JDK 17.0.16、Tika 4.2.0 实测如下。

| 上传文件名 | 实际内容 | Tika 检测 | 准入结果 |
| --- | --- | --- | --- |
| `proof.PNG` | PNG 图片 | `image/png` | 通过 |
| `proof.png` | HTML 文档 | `text/html` | 拒绝，内容类型不在允许列表 |
| `proof.txt` | PNG 图片 | `image/png` | 拒绝，文件名后缀与内容不符 |

各用例还检查了探测后源流保持打开、读取所得字节与原始内容一致、调用方关闭包装流后源流也关闭。

参阅 [Apache Tika 4.2.0 发布说明](https://tika.apache.org/4.2.0/index.html)、[Java API 指南](https://tika.apache.org/docs/4.2.x/using-tika/java-api/index.html) 和 [Detector 流约定](https://tika.apache.org/4.2.0/api/org/apache/tika/detect/Detector.html)。
