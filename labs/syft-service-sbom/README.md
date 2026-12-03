# Syft + npm 锁文件生成服务 SBOM

发布发货查询服务时，研发和运维需要知道每次发布解析到了哪些第三方组件，以及升级影响了哪几个版本。npm 在 `package-lock.json` 固定直接和传递依赖，Syft 把锁文件解析为软件物料清单（SBOM）。可以在 CI 对比相邻版本的组件标识和版本，再把清单和对应发布一起归档。

## 运行验证

从官方发行页下载适合系统的 Syft 1.57.2，按官方校验说明核对下载文件。将 Syft 放到 `PATH` 后，在仓库根目录执行下面的命令。也可以在命令末尾传入 Syft 二进制路径。脚本使用 Python 3 的标准库，读取已提交的锁文件，不需要执行 npm 安装。

```bash
python3 labs/syft-service-sbom/verify.py
```

脚本扫描 [升级前](fixtures/before/package-lock.json) 和 [升级后](fixtures/after/package-lock.json) 两份锁文件。每次只选择 npm 锁文件作为包扫描来源，分别生成仅运行依赖和含开发依赖的 Syft JSON，并对比实际的 PURL（带生态和版本的组件标识）及依赖关系。

| 验证项 | 实测结果 |
| --- | --- |
| 运行依赖清单 | 项目本身、`picocolors`、`strip-ansi@7.1.2` 和传递依赖 `ansi-regex@6.6.0`，共 4 条。报告记录了 `strip-ansi` 依赖 `ansi-regex` |
| 加入开发依赖 | 两个版本都多出 `typescript@5.9.3`，共 5 条。这份样例报告用包含范围区分开发依赖，依赖边仍显示原来的 3 条 |
| 版本变化 | 运行依赖清单只移除 `pkg:npm/picocolors@1.1.0` 并新增 `pkg:npm/picocolors@1.1.1` |

## 怎样接入发布流程

生成运行依赖清单时，可以在 CI 使用以下命令。这个变量决定是否纳入开发依赖，跨版本比较时保持扫描范围一致。

```bash
SYFT_CHECK_FOR_APP_UPDATE=false \
SYFT_JAVASCRIPT_SEARCH_REMOTE_LICENSES=false \
SYFT_JAVASCRIPT_INCLUDE_DEV_DEPENDENCIES=false \
syft scan dir:labs/syft-service-sbom/fixtures/before \
  --source-name shipment-tracking-service --source-version 1.0.0 \
  --override-default-catalogers javascript-lock-cataloger \
  -o syft-json=shipment-sbom.json
```

示例从源目录的锁文件取证。如果交付物是容器镜像，可以另外扫描最终镜像以确认部署包的组件。SBOM 还可以作为 Grype 等漏洞扫描器的输入，让漏洞检查使用同一份发布清单。

## 官方资料

- [Syft 1.57.2 发行版](https://github.com/anchore/syft/releases/tag/v1.57.2) · [下载校验](https://oss.anchore.com/docs/installation/verification/)
- [Syft JavaScript 包扫描与开发依赖](https://oss.anchore.com/docs/capabilities/javascript/) · [扫描器选择](https://oss.anchore.com/docs/guides/sbom/catalogers/) · [SBOM 输出格式](https://oss.anchore.com/docs/guides/sbom/formats/)
- [npm package-lock.json](https://docs.npmjs.com/cli/v10/configuring-npm/package-lock-json)
