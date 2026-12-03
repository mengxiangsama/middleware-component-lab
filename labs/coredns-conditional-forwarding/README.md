# CoreDNS 按内部域名后缀条件转发

## 在项目中解决什么问题

发货系统的 `api.shipping.corp.example` 和退货系统的 `api.returns.corp.example` 由不同团队维护。应用使用同一个 DNS 地址查询，入口 CoreDNS 按域名后缀把查询转给对应的权威服务器。实验还在入口直接维护 `lab.corp.example`，用来演示应用如何同时查询转发域和本地区域。[CoreDNS 服务与区域配置](https://coredns.io/manual/toc/#configuration)

## 两种职责怎么组合

1. 用 [权威 Corefile](Corefile.authority) 和 `file` 分别启动发货、退货 DNS。`shipping.zone` 和 `returns.zone` 包含实际 A、NS 和 SOA 记录。两个 `api` 名字各自返回本区域的地址，域内不存在的名称由权威服务器返回 `NXDOMAIN`，并在 Authority 区带上区域 SOA。[CoreDNS file 插件](https://coredns.io/plugins/file/)
2. [入口 Corefile](Corefile.front) 为两个后缀分别定义 server block，每块使用 `forward .` 指向对应的内部 DNS。`lab.corp.example` 由入口的 `file` 直接回答。脚本动态分配三个端口，所有监听和转发都使用 `127.0.0.1`。[CoreDNS forward 插件](https://coredns.io/plugins/forward/) · [bind 插件](https://coredns.io/plugins/bind/)
3. 在 Kubernetes 中，集群 CoreDNS 的 `kubernetes` 插件解析 `service.namespace.svc.cluster.local` 等 Service 名称。平台团队可以在同一 Corefile 增加企业内网后缀的 server block，并将 `forward` 目标替换为 CoreDNS Pod 可达的权威 DNS 地址。应用在 Pod 中使用集群 DNS，按完整域名访问发货或退货服务。Pod 的回环地址只对应本 Pod，实验中的回环端口用于本机验证。[Kubernetes 自定义 DNS](https://kubernetes.io/docs/tasks/administer-cluster/dns-custom-nameservers/) · [Pod 与 Service 的 DNS](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/)

## 怎么运行和验证

在 macOS ARM64 准备 Python 3、`dig` 和 `curl`，从仓库根目录运行。以下命令校验并运行官方 CoreDNS 1.15.0 原生二进制，退出后清理下载包和临时程序。发布包的 SHA-256 为 `fd2836620676aa0c86f003e4ac7eebe0caa89eba6b0ca9ee82242ec39237eb4c`。[CoreDNS 1.15.0 发布与校验文件](https://github.com/coredns/coredns/releases/tag/v1.15.0)

```sh
(
    set -e
    coredns_dir=$(mktemp -d)
    trap 'rm -r -- "$coredns_dir"' EXIT
    archive=coredns_1.15.0_darwin_arm64.tgz
    release=https://github.com/coredns/coredns/releases/download/v1.15.0
    (
        cd "$coredns_dir"
        curl -fsSLO --retry 2 --retry-all-errors "$release/$archive"
        curl -fsSLO --retry 2 --retry-all-errors "$release/$archive.sha256"
        shasum -a 256 -c "$archive.sha256"
        tar -xzf "$archive" coredns
    )
    python3 -B -u labs/coredns-conditional-forwarding/verify.py --binary "$coredns_dir/coredns"
)
```

手动验证时，在 Python 命令末尾加 `--serve`。保持该终端运行，在另一个终端把 `PORT` 替换成输出的 `Front port`，查询完成后按 `Ctrl+C` 退出。

```sh
PORT=64675
dig @127.0.0.1 -p "$PORT" api.shipping.corp.example. A +norecurse +noall +comments +answer
dig @127.0.0.1 -p "$PORT" api.returns.corp.example. A +norecurse +noall +comments +answer
dig @127.0.0.1 -p "$PORT" missing.shipping.corp.example. A +norecurse +noall +comments +authority
```

第三条查询的 `dig` 输出摘录如下。`aa` 表示权威回答，SOA 的所有者是 `shipping.corp.example.`。

```text
;; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 11084
;; flags: qr aa; QUERY: 1, ANSWER: 0, AUTHORITY: 1, ADDITIONAL: 1
;; AUTHORITY SECTION:
shipping.corp.example. 60 IN SOA ns.shipping.corp.example. dns-admin.shipping.corp.example. 2026120301 300 120 3600 60
```

2026-12-03 在 macOS 26.5 ARM64、CoreDNS 1.15.0 和 `dig` 9.10.6 上完成两次独立运行。测试先直查两个权威上游，再通过入口对照结果。

| 入口查询 | 实测结果 |
| --- | --- |
| `api.shipping.corp.example.` | `NOERROR`，带 `aa`，A 为 `192.0.2.10`。UDP 和 TCP 查询结果一致。 |
| `api.returns.corp.example.` | `NOERROR`，带 `aa`，A 为 `198.51.100.10`。 |
| `status.lab.corp.example.` | `NOERROR`，带 `aa`，入口的本地区域返回 `203.0.113.10`。 |
| 各区域下的 `missing` | `NXDOMAIN`，带 `aa`，Authority 区包含所属区域的 SOA。 |
| `outside.corp.example.` | `REFUSED`，入口只服务配置中的三个后缀。 |
