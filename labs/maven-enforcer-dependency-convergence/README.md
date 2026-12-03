# Maven Enforcer 在构建前检查依赖版本收敛

项目自己引入 `commons-lang3`，同时使用会传递引入它的 Commons Text。升级其中一个依赖后，两个路径可能要求不同版本。Maven 的依赖调解会选用其中一个版本，Enforcer 的 `dependencyConvergence` 可以在构建的 `validate` 阶段把两条路径作为错误报告。

| 组件 | 在项目中的用法 |
| --- | --- |
| Maven POM | 声明业务直接依赖。多模块项目可以在父 POM 的 `dependencyManagement` 统一管理已经核对过的版本。 |
| Maven Enforcer Plugin | 在 `validate` 阶段运行 `dependencyConvergence`，检查依赖图同一坐标的不同版本。 |
| 构建流水线 | 把 Maven 验证纳入每次构建，并用报错中的两条完整路径定位需要协调的版本。 |

## 接入步骤

1. 在 [POM](pom.xml) 中引入 Commons Text 1.15.0 与 Commons Lang 3.20.0。前者的 POM 也要求 Commons Lang 3.20.0。
2. 在 `build.plugins` 下加入 `maven-enforcer-plugin:3.7.0`，将 `enforce` 目标绑定到 `validate` 并启用 `dependencyConvergence`。
3. 运行下列命令。出现不同版本时，根据依赖路径核对业务库对目标版本的要求，再用统一版本配置或有明确理由的排除恢复收敛。该实验只运行验证阶段。

## 运行与验证

从仓库根目录使用 JDK 17 和 Maven Wrapper。

```sh
./mvnw -B -ntp -f labs/maven-enforcer-dependency-convergence/pom.xml validate
```

默认版本收敛，Enforcer 的 `DependencyConvergence` 通过。用以下命令模拟直接依赖仍固定在 3.12.0。

```sh
./mvnw -B -ntp -f labs/maven-enforcer-dependency-convergence/pom.xml \
  -Dlab.commons-lang3.version=3.12.0 validate
```

对照构建返回非零状态。报告一条路径是项目直接依赖的 3.12.0，另一条是 Commons Text 1.15.0 传递引入的 3.20.0。恢复默认属性再运行，验证通过。

## 官方资料

- [Maven Enforcer 依赖收敛规则](https://maven.apache.org/enforcer/enforcer-rules/dependencyConvergence.html)
- [Maven 依赖调解与管理](https://maven.apache.org/guides/introduction/introduction-to-dependency-mechanism.html)
