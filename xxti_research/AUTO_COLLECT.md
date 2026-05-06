# Auto Wait And Collect

If Bilibili returns `HTTP 412`, use this script to wait and retry automatically. It probes one target every 60 minutes by default. When the probe succeeds, it runs the full collection with one worker and a long delay.

```powershell
cd D:\github仓库\psychology-club-projects\xxti_research
python scripts/wait_and_collect_bilibili.py --targets data/raw/targets_batch3.csv --output data/raw/raw_comments_bilibili_public_auto.csv
```

Customize wait time:

```powershell
python scripts/wait_and_collect_bilibili.py --check-every-minutes 60 --max-hours 12 --collect-delay 10
```

Probe several targets each time:

```powershell
python scripts/wait_and_collect_bilibili.py --probe-targets 3 --check-every-minutes 60 --max-hours 12
```

`--probe-targets` is capped at 5. Full collection still runs with one worker.

Logs are written to:

```text
data/exports/auto_collect_bilibili.log
```

The script refuses intervals below 30 minutes. This avoids frequent probing while the public endpoint is limited.
