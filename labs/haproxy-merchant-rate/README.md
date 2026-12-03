# HAProxy + HTTP 报价接口按商户限流

## 在项目中解决什么问题

不同商户可能通过同一个出口 IP 调用运费报价接口。如果按 IP 计数，一个商户的突发请求会占用其他商户的额度。HAProxy 可以使用已认证的商户标识作为 stick table 的键，在请求到达报价服务前按商户限制调用频率。[HAProxy Stick Tables](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/proxying-essentials/custom-rules/stick-tables/)

## 网关和服务怎么一起用

1. 面向客户端的入口清除请求中的 `X-Internal-Merchant`，完成身份认证并确定商户后写入可信标识。实验在本机给两个商户分别生成临时测试凭据，由 [HAProxy 配置](haproxy.cfg)完成映射。生产中接入项目的认证与授权流程；如果由独立入口认证，内部限流监听器只向该入口开放。[HAProxy HTTP 请求规则](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/security/traffic-policing/)
2. 配置 `stick-table type string len 32 size 1k expire 20s store http_req_rate(4s)`，用 `track-sc0` 按可信商户标识关联请求。当前请求计入后，`sc_http_req_rate(0) gt 3` 时返回 HTTP `429`。`expire 20s` 控制不再使用的表项保留多久，`http_req_rate(4s)` 控制统计周期。[HAProxy 请求限流](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/security/traffic-policing/#limit-requests-per-day-sliding-window)
3. 通过限流的请求转发给报价服务。实验在转发前清除用于本地认证的凭据和用于计数的内部商户头，报价服务返回业务数据。多个网关实例部署时，要按实例策略核对计数范围；本实验使用单实例 stick table。[Stick table 同步](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/proxying-essentials/custom-rules/stick-tables/#synchronize-stick-tables-across-peers)

## 怎么运行和验证

准备 macOS ARM64、Python 3、Clang、Make 和 `curl`，从仓库根目录运行。脚本编译经发布方 SHA-256 校验的 HAProxy 3.5.0，完成验证后移除临时源码和可执行文件。下载包 SHA-256 为 `0b020ef39f9dc4eaa1e27bbb66c857666bbf0564530153fe4adf66fd62924d6c`。[HAProxy 3.5.0 源码与校验文件](https://www.haproxy.org/download/3.5/src/)

```sh
(
    set -e
    build_dir=$(mktemp -d)
    trap 'rm -r -- "$build_dir"' EXIT
    (
        cd "$build_dir"
        source_url=https://www.haproxy.org/download/3.5/src
        archive=haproxy-3.5.0.tar.gz
        curl -fsSLO --retry 3 --retry-all-errors "$source_url/$archive"
        curl -fsSLO --retry 3 --retry-all-errors "$source_url/$archive.sha256"
        shasum -a 256 -c "$archive.sha256"
        tar -xzf "$archive"
        make -C haproxy-3.5.0 -j4 TARGET=osx CC=clang
    )
    python3 -B -u labs/haproxy-merchant-rate/verify.py --binary "$build_dir/haproxy-3.5.0/haproxy"
)
```

已有 HAProxy 可执行文件时，运行 `python3 -B -u labs/haproxy-merchant-rate/verify.py --binary /path/to/haproxy`。代理和报价服务都绑定到动态分配的 `127.0.0.1` 端口。

2026-12-03 在 macOS 26.5 ARM64、Apple Clang 21、Python 3.13.7 和 HAProxy 3.5.0 上完成两次独立验证。

| 请求 | 实测结果 |
| --- | --- |
| 无凭据，只填写商户 B 的内部头 | HTTP 401。 |
| 商户 A 连续四次请求 | HTTP 200、200、200、429。 |
| 商户 A 超额后附带商户 B 的内部头 | 仍返回 HTTP 429。 |
| 同一来源 IP 的商户 B 附带商户 A 的内部头 | HTTP 200，报价服务收到请求 ID，内部头和凭据已经清除。 |
| 商户 A 静默两个统计周期后重试 | HTTP 200。 |
