# Python JSON Patch：有一步失败，不要让内存配置只改一半

## 这个组件在项目中解决什么问题

仓库路由规则批量更新，先把退货路线的额度从 4 调成 9，随后发现补丁基于旧版本。直接在正在服务的字典上顺序执行，库虽然报错，额度却已从 4 变成 9，版本仍停在 7。要在失败时保留整份旧配置，成功才同时发布版本和路由值。

## 怎么使用

1. Python 使用 [示例](verify.py) 的 `JsonPatch(...).apply(active, in_place=False)` 得到候选副本。把 revision 的 test 写在操作序列前面，提早拒绝明显过期的请求；后续仍可能因字段路径等失败，所以仍需副本。
2. 路线键含斜杠时按 JSON Pointer 转义：`north/returns` 在路径中写成 `north~1returns`。路径异常也要拒绝，记录错误种类或路径即可，不直接输出可能包含整份配置的异常文本。补丁执行后验证字段权限、类型、业务范围和版本推进，合格后才替换整份生效状态。示例是单进程快照，多写者仍需在保存处按修订号比较，不能把内存 test 当数据库并发锁。
3. 发生失败时保持已有快照；不能只检查库有没有返回异常。本例未提供 HTTP 接口，实际 HTTP PATCH 的原子性需由服务整体保证。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/jsonpatch-warehouse-atomic-candidate/requirements.txt
.venv/bin/python -B labs/jsonpatch-warehouse-atomic-candidate/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 / jsonpatch 1.33 / jsonpointer 3.0.0 实跑：旧版本 test 后置时，in_place 失败后原字典已变 9/版本7；副本模式下旧版本及坏路径均保留 4/版本7；正确补丁得到 9/版本8，未改南仓 5，重复使用旧版本补丁被拒。仅测试内存快照，不修改真实配置或 Kubernetes。

[python-json-patch API](https://python-json-patch.readthedocs.io/en/latest/mod-jsonpatch.html) · [RFC 6902 错误处理](https://www.rfc-editor.org/rfc/rfc6902#section-5) · [RFC 6901 路径转义](https://www.rfc-editor.org/rfc/rfc6901#section-4)
