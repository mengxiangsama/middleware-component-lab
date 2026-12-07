# JDK Properties：正确读出供应商的中文面单配置

## 这个组件在项目中解决什么问题

供应商用 `.properties` 配置面单标题和模板运单。新导出来的 UTF-8 文件含中文，有些还带文件头 BOM。用原来的读取方式不一定报错，却可能拿到乱码或找不到第一个配置项。目标是在发布模板前验证 `北仓-当日达/000021`，文件坏了就拒绝切换。

## 怎么使用

1. 为供应商明确约定 UTF-8，可以容忍文件开头一个 BOM；不要按平台默认字符集猜测。通用配置 API 中，`Properties.load(InputStream)` 按 ISO-8859-1 解释字节，`Properties.load(Reader)` 接收已解码字符。旧 ASCII 加 Unicode 转义的协议应另作明确处理。
2. 用严格 UTF-8 解码，在解码后、`load` 前只丢弃流开头的一个 BOM。其余字符不改写：

```java
Properties props = new Properties();
try (var in = new PushbackReader(Files.newBufferedReader(config, StandardCharsets.UTF_8), 1)) {
    int ch = in.read();
    if (ch != -1 && ch != 0xfeff) in.unread(ch);
    props.load(in);
}
```

3. 校验实际业务字段：标题非空，运单按字符串保留前导零，算出预期面单内容后才启用。不能用默认标题掩盖配置项缺失。本例不覆盖重复键、供应商多编码自动识别或 Spring 的配置来源。

合成配置示例：

```properties
label.title=北仓-当日达
tracking=000021
```

仓库根目录运行，准备 JDK 21，无第三方依赖：

```sh
java labs/jdk-properties-shipment-charset/Verify.java
```

实测 OpenJDK 21.0.13.1、Debian 13 x86_64：普通 `InputStream` 读取 UTF-8 返回成功但中文错误；严格 UTF-8 Reader 得到 `北仓-当日达/000021`。有 BOM 时不剥离会改变第一键，剥离后同样得到预期内容；旧 ASCII Unicode 转义能由旧路径正确读取；畸形 UTF-8 在读取阶段被拒绝。只验证字节到配置及面单字段，无真实打印机或供应商数据。

参考：[JDK Properties API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Properties.html) · [JDK Files.newBufferedReader](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html#newBufferedReader(java.nio.file.Path,java.nio.charset.Charset)) · [OpenJDK 21u 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/Properties.java)
