# XXTI 评论分类展示最终版

## 最终展示文件

直接双击打开：

```text
reports/12_reasons_showcase.html
```

这是一个纯静态 HTML 页面，样式已经写在文件内部，不需要服务器。

## 展示样本

展示页使用的 60 条样本在：

```text
data/processed/verified_12_reasons_showcase_samples.csv
```

规则：

- 12 个原因类别
- 每类 5 条代表评论
- 每条展示评论都经过一次 API 二次核验
- 页面里隐藏了 API、核验、置信度等技术字段，只保留适合课堂展示的内容

## 全量分类结果

全量分类结果：

```text
data/processed/classified_12_reasons_full.csv
```

被丢弃的评论：

```text
data/processed/dropped_12_reasons_full.csv
```

全量统计：

```text
总处理评论：2771
保留进入 12 类：1981
丢弃：790
```

## 关键脚本

```text
scripts/classify_12_reasons_with_openai.py
scripts/build_12_reason_showcase.py
scripts/repair_12_reason_showcase_samples.py
scripts/render_12_reason_showcase_html.py
```

常用命令：

```powershell
python scripts\render_12_reason_showcase_html.py
```

如果要重新跑全量分类，需要先配置：

```text
.env
OPENAI_API_KEY=你的 key
```

`.env` 已被 `.gitignore` 忽略，不会提交到 git。
