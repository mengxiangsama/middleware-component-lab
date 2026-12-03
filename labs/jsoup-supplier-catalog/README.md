# jsoup + Java 导入供应商商品目录

采购后台收到供应商的 HTML 目录后，可以按约定的页面结构提取 SKU、商品名和价格，再把符合展示规则的富文本说明送入预览。jsoup 负责解析 HTML、选择商品节点和清洗描述，Java 用 `BigDecimal` 保存价格精度。

## 怎样接入

1. 引入 `org.jsoup:jsoup:1.24.1`。取得供应商的 HTML 和原页面地址，传给 [SupplierCatalog](src/main/java/io/github/middlewarelab/jsoup/SupplierCatalog.java)。
2. 用 CSS 选择器 `main#supplier-catalog article.product-card[data-sku]` 匹配主目录中的商品卡片。`attr` 读取 SKU 和价格属性，`text` 提取商品名并解析 HTML 实体。
3. 对每张卡片的描述片段调用 `Jsoup.clean`。本例的 `Safelist` 允许段落、加粗、强调和链接，链接的 `href` 限定为 HTTPS。提供原页面地址后，相对链接可以转换成绝对链接。预览页面使用清洗后的描述 HTML。

## 运行验证

使用 JDK 17 在仓库根目录运行。测试读取仓库里的 [合成目录](src/test/resources/supplier-catalog.html)，首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/jsoup-supplier-catalog/pom.xml clean test
```

| 验证项 | 实测结果 |
| --- | --- |
| 主目录商品 | `CRATE-42` 周转箱 & 分隔板，29.90 元。`PAD-08` 防撞衬垫，8.05 元 |
| 目录范围 | 位于侧栏的 `AD-001` 未导入 |
| 描述标签和属性 | 保留段落与加粗、强调。移除 `mark` 及页面样式属性，保留“可叠放”等正文 |
| 描述链接 | 相对链接变为 `https://catalog.example/docs/crate-42`。旧版 HTTP 链接去除 `href`，保留显示文字 |

## 官方资料

- [jsoup 1.24.1](https://jsoup.org/news/release-1.24.1) · [CSS 选择器](https://jsoup.org/cookbook/extracting-data/selector-syntax)
- [Safelist 标签、属性及协议配置](https://jsoup.org/apidocs/org/jsoup/safety/Safelist) · [相对与绝对 URL](https://jsoup.org/cookbook/extracting-data/working-with-urls)
