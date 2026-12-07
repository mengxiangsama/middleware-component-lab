# Node.js fs：补写发货文件头，不要把汇总数字追加到文件尾

## 这个组件在项目中解决什么问题

发货导出先写固定宽度的总件数占位，再写明细。关闭行写入器后要补上实际 7 件。在 Linux 上用追加模式打开，即便指定了位置、返回也显示写成功，操作仍会追加到末尾，文件头留着 0。中文前缀的字符数也不是字节偏移。

## 怎么使用

1. 用同目录的独立临时文件先生成完整明细，预留固定宽度。关闭原写入端后用 `open(path, 'r+')` 打开已有草稿，非追加也不截断。
2. 利用 Buffer 的字节数计算文件定位，通过 `FileHandle.write(buffer, ..., position)` 写等长字段。先检查数值可表示，并核对 `bytesWritten`，不得把短写当完成。
3. 关闭再读取验收头、文件长度和正确明细；通过后才能发布。示例不替代断电时的同步或并发写入协调。

```js
const raw = Buffer.from('0007');
const position = Buffer.byteLength('合计件数=', 'utf8');
const handle = await open(draftPath, 'r+');
try {
  const { bytesWritten } = await handle.write(raw, 0, raw.length, position);
  if (bytesWritten !== raw.length) throw new Error('short write');
} finally {
  await handle.close();
}
```

从仓库根目录运行，需 Linux 与 Node.js 24，无 npm 依赖：

```sh
node labs/node-fs-shipment-header-offset/verify.mjs
```

实测 Debian 13 x86_64 / Node.js v24.22.3：`a` 成功写 4 字节但把 `0007` 放到了末尾；`r+` 若用 JS 字符串长度定位破坏 UTF-8；`r+` 用准确字节偏移则保留原长度，头为 0007、明细 `000021/2` 和 `000042/5` 不变。超出四位宽度前拒绝并保持草稿。只验 Linux 本机文件、串行写和合成报表，不涉及对象存储或真实发货。

参考：[Node.js FileHandle.write](https://nodejs.org/api/fs.html#filehandlewritebuffer-offset-length-position) · [Node.js v24 文件模块](https://github.com/nodejs/node/blob/v24.x/lib/internal/fs/promises.js) · [Linux pwrite](https://man7.org/linux/man-pages/man2/pwrite.2.html)
