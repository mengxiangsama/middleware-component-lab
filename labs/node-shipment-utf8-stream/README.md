# Node.js TextDecoderStream：分块导入 UTF-8 运单载荷

**解决什么问题**：承运商的 UTF-8 JSON Lines 清单可能把一个汉字或表情拆到两个字节块。逐块调用 `toString('utf8')` 可能把正常状态改成乱码。真正残缺的文件也不能只导入前几条再标记成功。

**怎么使用**：在 JSON 解析前把字节流接到 `new TextDecoderStream('utf-8', { fatal: true })`，按行解析解码后的文本。所有行、包括最后一行验证成功，才把暂存批次替换到正式数据。示例在 Node.js 24 运行，不需要安装 npm 包：

```bash
node labs/node-shipment-utf8-stream/verify.mjs
```

## 接到导入流程

1. 以原始字节读取文件或 HTTP 响应，不要先把每个块转为字符串。对 Node.js Readable 可以用 `Readable.toWeb(input).pipeThrough(new TextDecoderStream('utf-8', { fatal: true }))`。
2. 解码流会攒住不完整的字符；下游仍要攒住不完整的行，因为字符完整不代表 JSON 已到行尾。示例接受没有末尾换行但 JSON 完整的文件。按合同校验运单号是字符串，保留 `000021` 中的前导零。
3. 读取必须到正常结束，否则即使中途已看到合法行，也不替换之前正式批次。大文件用有大小和行数上限的暂存表或临时文件，而不是把所有行留在内存。文件完整性还可核对承运商提供的条数、摘要或批次编号，解码成功本身不证明没有缺少完整的最后几行。

## 核对结果

- 一个汉字被拆开时，分块直接解码会出现替代字符；流式方法按每一种单次字节边界以及逐字节输入重放，得到两条正确运单，状态“已发货🚚”保持不变。
- 第二条记录在最后一个汉字中被截断、正常字节中间损坏、运单号误发成数字，均被拒绝；已经解析的合法行不会提前替换“上次导入”。
- 完整批次通过后，读取发布结果，核对 `000021` 和 `000022`。

验证用真实 Node.js 字节流和编码器，模拟输入块及内存批次。未做线上 HTTP 传输、磁盘和数据库事务或性能测试。 [Node.js TextDecoderStream](https://nodejs.org/docs/latest-v24.x/api/webstreams.html#class-textdecoderstream) · [WHATWG 编码标准](https://encoding.spec.whatwg.org/#interface-textdecoderstream)
