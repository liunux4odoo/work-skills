# Oh My PPT 投递步骤

仅在用户明确要求投递时执行。

## 1. 拷贝资料

包根对应 Oh My PPT 的会话目录：

```bash
STORAGE="<storage_path>"
SESSION_ID="<会话目录名>"
mkdir -p "$STORAGE/$SESSION_ID/refs"
cp -f refs/*.md "$STORAGE/$SESSION_ID/refs/"
```

`ref.md` 内的 `refs/xx.md` 直接解析为 `<会话目录>/refs/xx.md`，无需改写。

`<storage_path>` 取自 Oh My PPT「设置 → 常规 → 存储」。

## 2. 上传入口文件

新建会话时把 `ref.md` 作为「参考文档」上传。

上传后的文件名为 `docs/ref--<hash>.md`。`ref.md` 内的相对路径保持不变。

## 3. 操作顺序

1. 新建会话并上传 `ref.md`。
2. 创建完成后立刻拷贝 `refs/`。
3. 若首轮生成已完成，点「重新生成」。

创建会话会立即开始生成。

## 4. 定位会话目录

```bash
ls -td "$STORAGE"/*/ | head -1
```

## 5. 约束

- 一次只投递一个会话。
- 不写自动投递守护脚本。
- 不同时将同一份 `refs/` 投放进多个会话。
