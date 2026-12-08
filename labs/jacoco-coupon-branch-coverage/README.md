# JaCoCo 行覆盖与分支覆盖：绿了优惠券那一行，不等于两个结果都验证了

## 这个组件在项目中解决什么问题

商城规则是满 100 元可以用券。只测试 100.00 元时，金额判断那一行已经执行过，行覆盖显示满分，但 99.99 元的拒绝路径未被执行。JaCoCo 可分开报告代码行与字节码分支，发布门禁应按关键规则读分支和测试断言。

## 怎么使用

1. 用 JDK 21 编译并保留行号，运行测试 JVM 时添加 [JaCoCo agent](verify.sh)。每组测试写不同的 exec 文件且禁用 append，避免上一组运行覆盖混入。
2. 用 JaCoCo CLI 对同一版本的 class 生成 XML。在关键方法内分别核对 `LINE` 和 `BRANCH`；测试本身仍要断言真实业务输出。脚本选取一个判定方法，不把结果推广为整个项目的覆盖率。
3. 关键业务至少检查阈值两侧和边界包含关系。分支覆盖不是覆盖全部金额、券与订单组合，也不会发现测试把预期写错。

```sh
# JDK 21、Python 3、curl、sha256sum；JAR、class 和报告仅留在独立临时目录。
sh labs/jacoco-coupon-branch-coverage/verify.sh
```

Debian 13 x86_64 / JDK 21.0.13.1 / JaCoCo 0.8.14 实跑。只测 100.00 合格，Coupon.canUse 的 LINE 1/1、BRANCH 1/2；再测 99.99 不合格，LINE 仍 1/1、BRANCH 为 2/2。真实 agent 和 CLI XML 核对，不需要 Maven 插件或真实券库，不说明多商品、并发或规则组合都正确。

[JaCoCo Coverage Counters](https://www.jacoco.org/jacoco/trunk/doc/counters.html) · [CLI](https://www.jacoco.org/jacoco/trunk/doc/cli.html) · [官方 0.8.14](https://github.com/jacoco/jacoco/releases/tag/v0.8.14)
