# 成片自定义字体（阶段 B）

将 **已获授权** 的 TTF/OTF 放在本目录，并在 `config/media_fonts.yaml` 对应条目的 `bundled_files` 中登记文件名。

## 免授权示例（霞鹜文楷，OFL）

1. 从 [LXGW WenKai](https://github.com/lxgw/LxgwWenKai) 下载 Release 字体。
2. 复制到本目录：
   - `LXGWWenKai-Regular.ttf`
   - `LXGWWenKai-Bold.ttf`
3. 在设置 → 成片模板 → **字体组合预设** 选「霞鹜文楷」，或手动选 `lxgw_wenkai` / `lxgw_wenkai_bold`。

Remotion 出片时会自动把字体复制到 `remotion/public/runtime/...` 并注入 `@font-face`。

## 随仓库分发的字体（可商用）

以下文件已纳入 Git，安装/克隆后即可在成片模板中使用：

| 文件 | 预设 / font_id |
|------|----------------|
| `SourceHanSerifCN-*.otf` | 预设「思源宋体」、`source_han_serif_sc*` |
| `PingFangLaiJiangHuLangTi.ttf` | 预设「平方赖江湖琅琊体」、`pingfang_lai_jianghu_langti` |
| `AlimamaShuHeiTi-Bold.ttf` | `poster_display`（海报快讯封面大字） |
| `SpaceGrotesk-Variable.ttf` | `space_grotesk`（英文/数字标签，许可见 `SpaceGrotesk-OFL.txt`） |

思源宋体为 **OFL**；平方赖江湖琅琊体族名为「平方赖江湖琅琊体」，按项目约定可商用分发。

## 商用字体（如金陵体）

1. 确认授权后放入例如 `JinLing.ttf`。
2. 使用预设「金陵体标题」或 `typography.title_font_id: jinling_sc`。
3. **不要**将未授权字体提交到 Git（本目录 `*.ttf` / `*.otf` 已在 `.gitignore` 中忽略）。

参见 `fonts.example.yaml`。
