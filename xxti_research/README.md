# XXTI Personality Sharing Research

这个目录是一套用于研究“用户为什么分享人格测评结果”的最小数据管线。它不绑定具体平台，先处理你已经收集到的公开评论 CSV，再完成清洗、抽样、OpenAI API 多标签分类和汇总统计。

## 目录

```text
xxti_research/
  data/
    raw/
    processed/
    samples/
    exports/
  db/
  scripts/
```

## 数据流

1. 把原始评论放到 `data/raw/raw_comments.csv`
2. 运行清洗脚本，生成 `data/processed/cleaned_comments.csv`
3. 抽样一部分给人工检查，生成 `data/samples/sample_for_manual_label.csv`
4. 调用 OpenAI API 分类，生成 `data/processed/classified_comments.csv`
5. 汇总标签比例和平台差异，生成 `data/exports/`

## 原始 CSV 字段

`data/raw/raw_comments.csv` 至少需要这些字段：

```csv
platform,country_group,language,post_id,post_context,comment_text,created_at,like_count,reply_count,self_reported_age_group,life_stage,author_id
```

说明：

- `platform`：平台名，例如 `xiaohongshu`、`weibo`、`reddit`、`youtube`
- `country_group`：建议填 `china`、`overseas`、`unknown`
- `language`：例如 `zh`、`en`、`ja`、`ko`
- `post_context`：原帖语境，简短描述即可，例如 `SBTI result sharing post`
- `comment_text`：评论正文
- `self_reported_age_group`：只填用户公开自报年龄段，例如 `00后`、`30+`、`unknown`
- `life_stage`：生命阶段线索，例如 `student`、`worker`、`parent`、`unknown`
- `author_id`：如果有，脚本会转成哈希；后续分析不会保留原始作者 ID

不要保存真实姓名、主页链接、头像、精确地址、手机号、微信号等可识别信息。

## 放目标链接

如果你先收集目标帖子/视频链接，把它们放到：

```text
data/raw/targets.csv
```

推荐字段：

```csv
platform,url,post_context,country_group,language,max_comments,notes
```

也可以把链接一行一个放进：

```text
data/raw/targets.txt
```

建议保存为 UTF-8。Windows 终端有时会把中文路径显示成乱码，但只要文件是 UTF-8，Python 脚本可以正常读取。

如果你是手动复制评论，先粘贴到：

```text
data/raw/manual_comment_import.csv
```

确认字段没问题后，可以再合并到 `data/raw/raw_comments.csv`。

## 安装依赖

```powershell
cd D:\github仓库\psychology-club-projects\xxti_research
pip install -r requirements.txt
```

## 初始化数据库

```powershell
python scripts/init_db.py
```

## 清洗评论

```powershell
python scripts/clean_comments.py
```

## 保守采集公开 B站评论

`scripts/collect_public_bilibili.py` 会读取 `data/raw/targets.csv` 中的平台和链接，只处理 `bilibili`。它不使用登录态、Cookie、验证码绕过或模拟 App，只尝试访问公开可返回的网页接口；失败会写入日志。

```powershell
python scripts/collect_public_bilibili.py
python scripts/clean_comments.py
```

采集日志会写到：

```text
data/exports/public_collect_log.csv
```

如果目标很多，建议保守运行：

```powershell
python scripts/collect_public_bilibili.py --output data/raw/raw_comments_bilibili_public.csv --append --workers 1 --delay 5 --no-sub-replies
```

`--workers` 虽然支持低并发，但脚本会把最大值限制为 3。B站公开接口可能返回 `HTTP 412` 或 `-352`，这通常表示公开访问限制；脚本不会尝试绕过限制。失败目标可以从 `data/exports/public_collect_log.csv` 里筛出，稍后低频重跑。

## 抽样人工标注

默认抽 300 条：

```powershell
python scripts/sample_for_labeling.py
```

指定数量：

```powershell
python scripts/sample_for_labeling.py --n 500
```

## 调用 OpenAI API 分类

先复制 `.env.example`，把你的 key 放到环境变量里，或直接在系统环境变量设置 `OPENAI_API_KEY`。

```powershell
$env:OPENAI_API_KEY="你的 API Key"
python scripts/classify_with_openai.py --limit 100
```

确认输出没问题后再跑全量：

```powershell
python scripts/classify_with_openai.py
```

默认模型是 `gpt-5-mini`。可以改模型：

```powershell
python scripts/classify_with_openai.py --model gpt-5.4-mini
```

## 汇总结果

```powershell
python scripts/analyze_results.py
```

会生成：

- `data/exports/summary_by_label.csv`
- `data/exports/summary_by_platform.csv`
- `data/exports/summary_by_country_group.csv`

## 分类标签

每条评论可以有多个标签：

- `self_display`：自我展示/炫耀
- `belonging`：寻求认同/找同类
- `interaction`：求互动/刷存在感
- `uniqueness`：追求独特/稀有身份
- `self_acceptance`：自我和解/自我理解
- `self_mockery`：自嘲/压力释放
- `trend_following`：跟风娱乐
- `skepticism`：质疑测试/反讽
- `other`：其他

建议先跑 100-300 条，人工检查分类稳定后再跑 1-2 万条。
