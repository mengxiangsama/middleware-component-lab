# OkHttp 商品价缓存与 ETag 重新验证

商品详情服务频繁调用内部定价接口时，旧价格只能在定价服务确认资源没变后继续使用。定价接口为每个版本生成 `ETag`，OkHttp 发送条件请求。价格没变时，服务返回 `304` 并省去响应体。版本改动后，服务返回新的价格和标签，OkHttp 更新磁盘缓存。

| 组件 | 在项目中的职责 |
| --- | --- |
| 定价 HTTP 服务 | 为每个商品、币种和价格版本生成标识，检查请求的 `If-None-Match`，再决定复用旧表示或返回新内容。 |
| OkHttp JVM | 在复用的 `OkHttpClient` 上开启磁盘缓存，读完响应体后自动保存，以后按 HTTP 缓存规则重新验证。 |
| JDK HttpServer 与 JUnit | 在本机模拟定价接口，逐次核对请求头、源站响应码和业务代码读到的价格。 |

## 接入步骤

1. 在 [Maven 依赖](pom.xml) 中引入 `com.squareup.okhttp3:okhttp-jvm:5.5.1`。在应用启动时创建带 `Cache` 的共享客户端，为同一个缓存实例准备独占的磁盘目录和容量上限。示例容量为 1 MiB。
2. 让价格接口为成功读取返回 `ETag`。示例的 `Cache-Control: private, max-age=0` 允许私有客户端缓存，每次复用前需要联系源站。匹配当前标签时回 `304`，标签变化时回新的 `200` 和响应体。
3. 调用方发送普通 GET，读完并关闭响应体。OkHttp 缓存存有上次版本时会自动带上 `If-None-Match`。可分别从 `networkResponse().code()` 和 `cacheResponse().code()` 观察网络验证及缓存结果。
4. 若响应随租户或币种改变，应用需要先明确 URL 或 `Vary` 的区分方式。含敏感数据且不适合落盘的接口可发送 `Cache-Control: no-store`。

## 运行与验证

在仓库根目录使用 JDK 17，首次执行需能下载 Maven 依赖。服务只绑定本机随机端口，JUnit 为缓存分配临时目录。

```sh
./mvnw -B -ntp -f labs/okhttp-product-cache-revalidation/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/okhttpcache/ProductCacheTest.java) 连续发出四次 GET。两次网络 `304` 都由 OkHttp 合并成调用方可正常读取的 `200` 响应。

| 请求 | 源站收到的 `If-None-Match` | 源站状态 | 客户端读到的价格（分） |
| --- | --- | --- | ---: |
| 第一次读取 | 无 | 200 | 4900 |
| 版本未变 | `"v1"` | 304 | 4900 |
| 改价后 | `"v1"` | 200 | 5200 |
| 新版本未变 | `"v2"` | 304 | 5200 |

断言 OkHttp 记录 4 次请求、4 次访问源站和 2 次缓存命中。这个配置减少重复传输，源站仍要收到请求并判断版本。

## 官方资料

- [OkHttp 5.5.1 缓存与条件命中](https://github.com/square/okhttp/blob/parent-5.5.1/docs/features/caching.md)
- [RFC 9111 §4.3 缓存验证](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.3)
