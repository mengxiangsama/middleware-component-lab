# MySQL 部分编辑商品：没传价格、撤回价格、设为零是三件事

**解决什么问题：** 运营只修改商品备注，旧接口用 `JSON_VALUE` 读不到金额就把价格覆盖为 NULL；若又用 COALESCE 把空值当原值，明确的撤价也执行不了。真正设置 0 分应是有效报价。

**怎么使用：** 约定省略 `price_cents` 是保留，显式 JSON null 是撤回，非负整分是发布。先查 JSON 路径是否存在，再校验类型和值，不能靠一个可空数值承载三种意图。随后在短事务内锁读 SKU 当前版本；旧版直接冲突，不更改新版本。不要把“撤回公开报价”当作商品下架或支付退款。

## 最小接入

1. 运营 API 在鉴权后传入 SKU、预期版本及经过输入审查的更新对象。拒绝字段重复、未知字段、字符串金额、负数与小数。上述撤价约定只有明确提供撤价权限/业务规则的接口才可用。
2. 在 [decode.sql](decode.sql) 中用 `JSON_CONTAINS_PATH` 和 `JSON_TYPE` 将输入解成 KEEP、WITHDRAW、SET；[事务代码](check.py)把备注、价与版本一起写并提交。真实读端要继续区分 SQL NULL 和 0。已经有独立的列表版本根行时，要在同一事务推进并保持[一致锁顺序](../mysql-sku-price-read-view/README.md)，本例只用 SKU 版本。
3. 已受理的同版本提交再次发送时会因旧版本冲突；这能保护新版，不是“同号回原响应”的幂等协议。需要可查回执时另加原请求键，不换成盲写。

```bash
sh labs/mysql-sku-price-edit/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-sku-price-edit/verify.sh
```

依赖 Linux x86_64 非 root、Python 3、curl、dpkg-deb 和网络，脚本启动独立 MySQL 8.0.46 回环实例。实测 ¥12.99 在只改备注时保留，显式撤回后为 NULL，设置 0 后是真零。旧撤回命令、字符串、小数、负价与重名字段都不覆盖第 4 版。未验证生产 HTTP、审批、缓存、多个 SKU 或同时写入。

参考：[MySQL JSON 路径函数](https://dev.mysql.com/doc/refman/8.0/en/json-search-functions.html) · [JSON_TYPE](https://dev.mysql.com/doc/refman/8.0/en/json-attribute-functions.html)。
