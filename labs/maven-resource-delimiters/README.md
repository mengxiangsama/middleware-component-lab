# Maven：构建版本可固化，发货仓库地址仍留到运行时

**解决什么问题：**应用想把项目版本写进打包资源，但仓库地址按部署环境提供。Maven 过滤资源时若同时识别 `${...}`，构建侧同名属性可能提前把运行时占位符替换，导致同一个产物部署到多个环境时仍携带构建地址。

**怎么使用：**只给需要处理的文本目录开启过滤，统一用 `@project.version@` 等自选分隔符；在 Resources Plugin 设置 `useDefaultDelimiters=false` 并显式声明 `@`。运行时属性继续写成 `${WAREHOUSE_ENDPOINT}`。不要把明文凭据放进构建属性；发布前直接检查输出资源，而不只看 POM。

1. 准备 JDK 21、curl、sha512sum、unzip，从仓库根执行 `sh labs/maven-resource-delimiters/verify.sh`。脚本用单独下载的 Maven 3.9.11 和 Resources Plugin 3.3.1，不共用本地 Maven 仓库。需要内部批准代理或镜像时，通过 `LAB_MAVEN_SETTINGS` 传入 Maven 设置文件的绝对路径。
2. 两次构建都将版本替换为 1.2.3。反例开启默认分隔符，运行时地址被提前替换成无效示例域名 `https://build.invalid`；正确配置只替版本，地址仍是 `${WAREHOUSE_ENDPOINT}`。
3. 示例只运行 `resources:resources` 检查输出文本，不启动 Spring、不验证实际运行时绑定或构建后的产物签名。

Debian 13 / OpenJDK 21.0.13.1 / Maven 3.9.11 / Resources Plugin 3.3.1。只用合成配置。构建输出、Maven 解包及隔离仓库均随实验清理。

[Maven Resources 过滤指南](https://maven.apache.org/guides/mini/guide-filtering-resources.html) · [插件 delimiters 参数](https://maven.apache.org/plugins/maven-resources-plugin/resources-mojo.html#delimiters) · [插件 3.3.1 上游实现](https://github.com/apache/maven-resources-plugin/blob/maven-resources-plugin-3.3.1/src/main/java/org/apache/maven/plugins/resources/ResourcesMojo.java)
