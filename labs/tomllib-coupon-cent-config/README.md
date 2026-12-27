# Python tomllib：TOML 里的 0.29 元应精确变成 29 分

**解决什么问题？** 优惠券门槛由 TOML 配置管理。Python 默认把 `0.29` 读成二进制浮点数，直接乘 100 再转 int，在此版本得到 28 分。线上校验会让差一分的订单也能用券。

**怎么使用？** 读取 TOML 时用 `parse_float=Decimal` 接住原始数字，再校验有限数值、金额范围和整分契约。把 `0.2900` 归一为 29 分；不要悄悄舍入 `0.291`，它不符合“两位有效小数”的配置接口。校验通过才替换运行中的阈值；失败保留上一个版本。需要同时变更适用商品和金额时，见[一次预览只读一版](#scoped-preview)。

```toml
[coupon]
minimum = 0.29
```

```python
config = tomllib.loads(text, parse_float=Decimal)
# 校验 Decimal 精度、有限值和业务范围，再统一为整数分。
```

整数元和小数元都可按业务契约接受；布尔与字符串不要用宽松类型转换。TOML 支持写 `nan` 和 `inf`，金额字段必须明确拦截。也可以在配置中直接使用清晰的 `minimum_cents=29`，避免元和分混用。

## 最小实测

Python 3.12 标准库，无额外依赖，从仓库根运行：

```sh
python3 -B labs/tomllib-coupon-cent-config/verify.py
```

验证默认浮点路径为 28，精确路径为 29，实际判断拒绝 28、允许 29；整数与末尾零可用，7 份坏配置都不覆盖旧门槛。这里只测试内存配置和门槛，不访问优惠券服务、生产配置或支付流程。

[Python tomllib.parse_float](https://docs.python.org/3.12/library/tomllib.html) · [TOML 浮点数定义](https://toml.io/en/v1.0.0#float) · [CPython 解析测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_tomllib/test_data.py)

<a id="scoped-preview"></a>
## 改券范围时，为什么两版都差一分钱却能用券？

**每次预览开始时固定一份完整规则。** 结算页有 A 28 分和 B 99 分。旧券只限 A 满 29 分，新券只限 B 满 100 分。两版都不能用。如果第一行读旧范围，第二行读新范围，就会拼出 127 分，错误通过新门槛。

这个方案用于单个 Python 进程中的一张限品券预览。已有数据库规则、需要多实例统一发布或下单核销时，按[同库限品券方案](../../docs/scenarios/coupon-scoped-threshold.md)复核，不能信任客户端提交的预览结果。

### 接入预览服务

将 [preview.py](preview.py) 放入项目模块目录。Python 3.11+ 标准库即可。每个文件只包含这一张券，金额单位为元，使用上游分配的递增正整数版本。

```toml
[coupon]
revision = 1
minimum = 0.29
spus = ["A"]
```

```python
from preview import Preview

service = Preview("coupon.toml")
revision, eligible_cents, allowed = service.quote_cart([(101, "A", 28), (102, "B", 99)])
# (1, 28, False)
```

- 输入由服务端提供，每个勾选行传[唯一行号](#cart-line-id)、原始 SPU 字符串和已算好的非负整数分小计。多行同一商品分别累计。先按范围过滤，再比较金额。单纯做金额校验可用 [原示例](verify.py)，它不检查范围。
- 文件发布者在同目录写完临时文件再替换。收到变更事件后调用 `service.reload("coupon.toml")`。先读完并验证，再持短锁比较版本、替换不可变规则。一次报价只在开始时取一次引用，遍历期间不占锁。并发改版后，在途请求仍返回原版本。
- 新版成功返回 True，同版同内容返回 False。旧版、同版异值、空范围、重复编码、漏项及非整分金额都抛出 ValueError，文件不可读抛出 OSError。调用方需要记录失败并告警，旧快照仍在。修正输入并使用更高版本重试。首次加载失败没有旧值，不开放预览。若业务不能容忍旧券继续显示，调用方应暂停展示。
- 保留旧值只在当前进程有效。没有持久最高版本、自动文件监听、跨机同步、领券状态检查、锁券或核销。重启前要核对磁盘上的批准版本。金额限定 0.01 至 10000 元，不能用于零门槛券。

### 运行与核对

从仓库根执行。第二条命令运行[文件替换和并发验证](verify_preview.py)，在读完第一行后暂停旧请求，替换文件并完成新请求，再继续旧请求。

```sh
python3 -B labs/tomllib-coupon-cent-config/verify.py
python3 -B labs/tomllib-coupon-cent-config/verify_preview.py
```

2026-12-24，macOS 26.5 arm64，Python 3.13.7。原七种无效金额回归通过。原解析函数遇到字段名拼错和非表配置分别抛出 KeyError 和 TypeError，现统一为 ValueError。以下对照在 50 个临时目录中重复通过。

```text
per-line reload: 127/100 YES (incorrect)
cart=127; in-flight v1 eligible=28/29 NO; new v2 eligible=99/100 NO
12 rejected reloads + missing file retained v2; replay unchanged; v3 99/99 YES
```

12 次无效更新和一次文件丢失后仍按第二版判断。同版 1 元与 1.00 元等价。第三版将 B 的门槛改为 0.9900 元，99 分恰好通过，仅 A 消费 500 分仍不可用。参考 [解析参数](https://docs.python.org/3.13/library/tomllib.html)、[金额校验](https://docs.python.org/3.13/library/decimal.html)、[锁](https://docs.python.org/3.13/library/threading.html)、[上游测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_tomllib/test_misc.py)、[文件替换](https://docs.python.org/3.13/library/os.html)。

<a id="cart-line-id"></a>
## 一行 15 分的商品被拼进两次，为什么过了 29 分门槛？

旧入口 `quote` 只收到商品和金额，两条相同输入会得到 30 分。只有上游已保证行唯一时才用它。结算页从多张表拼接勾选行时，用上面的 [quote_cart](preview.py)，传同一购物车快照内稳定的正整数行号。不能按查询结果重新编号，也不能按 SPU 或金额去重。

每次请求独立记录已见行号，额外空间随行数增长。先验行号再过滤商品，即使第二次出现的行已改成券外商品，也抛出 `ValueError`。此时不展示可用结论，重新获取权威购物车，仍冲突则停止重试并核查。换序重算不继承上次的行号集合。这里只读预览，不产生占券记录。多实例与核销见[同库方案](../../docs/scenarios/coupon-scoped-threshold.md)。

从仓库根执行 `python3 -B labs/tomllib-coupon-cent-config/verify_preview.py`，检查新增输出。

```text
same ID rejected; corrected 15/29 NO; distinct IDs and replay 30/29 YES
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7 标准库，两次运行均拒绝同号原样重复、改价、改商品和五种非法编号。修正后单行不达标，两行同款同价及倒序重算均达标。遍历时替换 TOML 文件，在途请求仍用旧版。未验证上游快照完整性、跨进程同步或真实下单。

[解析器](https://github.com/python/cpython/blob/v3.13.7/Lib/tomllib/_parser.py) · [测试示例](https://github.com/python/cpython/blob/v3.13.7/Lib/test/test_tomllib/test_data.py) · [接口文档](https://github.com/python/cpython/blob/v3.13.7/Doc/library/tomllib.rst)

<a id="preview-restart"></a>

## 配置文件回退后，重启怎样避免限品券按旧门槛放行？

[限品券预览](../../docs/scenarios/coupon-scoped-threshold.md#preview-restart)原有的内存版本号随进程退出而丢失。单机部署可能带回旧文件时，在发布目录外为一张券保留一个可信 SQLite 文件，保存完整 TOML。仅保存版本号无法恢复商品范围和门槛。

1. 初次部署从核准的规则文件初始化一次。后续启动直接使用 [StoredPreview](preview.py)。禁止把初始化当作缺库时的自动降级。已初始化的表再次建表会报错，现有数据保留。
2. 发布时调用 reload。先按原规则校验，再用 BEGIN IMMEDIATE 取得写入资格，读取当前版本并比较。旧版或同号异义抛出 ValueError，同号等价返回 False，新版提交后返回 True。恢复旧业务条件也要发新版本。锁超时后先重读，再有限重试。
3. 每次 quote_cart 从数据库取一次完整规则，关闭连接后遍历服务端购物车。已开始的预览用旧版，之后的预览读新版。库打不开或规则损坏时应提示暂不可核价并查档。数据库与部署文件共同回档需另查外部发布记录。

~~~python
# 首次受控初始化时单独执行 StoredPreview.bootstrap(db, approved)
from preview import StoredPreview
preview = StoredPreview(db)
revision, cents, eligible = preview.quote_cart([(1, "A", 29), (2, "B", 99)])
~~~

从仓库根使用带 sqlite3 的 Python 3.11+ 标准库运行[临时文件测试](verify_restart.py)。

~~~sh
python3 -B labs/tomllib-coupon-cent-config/verify_restart.py
python3 -B -O labs/tomllib-coupon-cent-config/verify_restart.py
python3 -B labs/tomllib-coupon-cent-config/verify_preview.py
python3 -B labs/tomllib-coupon-cent-config/verify.py
~~~

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。普通和优化模式均得到

    inflight=v1 memory_restart=29/29:YES stored_restart=99/100:NO
    missing_db=blocked conflict=blocked replay=unchanged v3=99/99:YES

父进程读取第一行后，子进程把 A 满 29 分改为 B 满 100 分，提交后直接退出。父进程完成原预览，再把文件换回第一版并重建预览对象。持久版仍拒绝 99 分，第三版把 B 门槛调为 99 分后才通过。另验缺库、重复初始化、非法金额、同号冲突和重放。原并发预览、重复行与金额测试通过。未验证提交中断、断电、跨主机同步或真实核销。

[SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [连接模式](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/sqlite3.rst) · [事务测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_sqlite3/test_transactions.py) · [TOML 测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_tomllib/test_misc.py)
