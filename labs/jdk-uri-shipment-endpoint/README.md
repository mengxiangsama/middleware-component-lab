# JDK URI：承运商基础地址带版本时，不丢掉路径前缀

**解决什么问题：**服务把承运查询基础地址配置成 `https://carrier.example.invalid/carrier/v1`，再解析相对路径。不带末尾斜杠时，`v1` 被当成最后一个路径段替换。若请求命中平台兜底，HTTP 200 仍可能不是运单详情。

**怎么使用：**在配置入口把基础地址明确规定为目录（路径以 `/` 结尾），再用 `URI.resolve` 拼无开头斜杠的相对业务路由。上线探测核对业务单号和件数，而不只检查状态码。目录、查询值和业务标识按接口契约构建，不拿任意外部字符串当基础 URI。

1. 准备 JDK 21，从仓库根运行 `java --add-modules jdk.httpserver labs/jdk-uri-shipment-endpoint/Verify.java`。示例只用自己的两个 JDK HTTP 组件，在回环端口发送查询。
2. 三组请求均为 200。基础路径缺尾斜杠，实际到了 `/carrier/shipments/000021`；业务路径误带前导斜杠，实际到了 `/shipments/000021`。两笔都是兜底。
3. 正确组合访问 `/carrier/v1/shipments/000021?warehouse=east`，核对后端确实收到整个路径、查询和返回 `000021,7`。

Debian 13 / OpenJDK 21.0.13.1，合成回环服务。没有接承运商、HTTPS、代理或配置加载系统；不等同于任意用户地址或路径的安全校验。实际项目仍需要正常的配置校验和授权边界。

[JDK 21 URI.resolve](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/net/URI.html#resolve(java.lang.String)) · [RFC 3986 相对 URI 解析](https://www.rfc-editor.org/rfc/rfc3986#section-5.2) · [OpenJDK 21u 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/net/URI.java)
