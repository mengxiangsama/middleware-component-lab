# Node.js Intl.Collator：自然顺序分页不能漏掉同排位的 SKU

**解决什么问题：** 仓库按自然顺序看 SKU，希望 2 排在 10 前。但数字排序可把 `SKU-42` 与 `SKU-000042` 视为同一排位。下一页如果只筛选“排序值严格大于上一条”，可能跳过另一个真实 SKU。

**怎么使用：** `Intl.Collator("zh-CN", { numeric: true })` 仅提供显示主排序，另用原始唯一 ID 做二级全序。列表排序和游标筛选必须用同一个比较规则，游标保留唯一 ID，不按 `compare()==0` 去重。本例 ID 范围是 ASCII 字符，二级比较直接用 JS 字符串顺序；不要假定和其他数据库排序规则相同。若数据由服务端分页排序，比较规则要在那里一致，并避免 locale 或 ICU 版本更换后沿用旧游标。

```sh
node labs/node-sku-collation-cursor/verify.mjs
```

无需第三方依赖。真实 Node.js 24.22.3 / Linux，用固定合成清单核对第一页为 2、10、000042；只用自然排序游标时第二页只有 103；补唯一 ID 比较后第二页为 42、103，两页覆盖全部且不重。这只验证单机静态列表、指定 locale 和实际 ICU，未验证并发写入、数据库索引或真实看板。

[ECMAScript Intl.Collator](https://tc39.es/ecma402/#sec-intl.collator) · [Node.js ICU](https://nodejs.org/docs/latest-v24.x/api/intl.html) · [上游排序器测试目录](https://github.com/tc39/test262/tree/main/test/intl402/Collator)
