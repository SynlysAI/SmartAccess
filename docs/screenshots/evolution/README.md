# 进化页截图

由 `scripts/capture_evolution_screens.py` 使用 stub 工作台生成，不接触真实仪器。

| 文件 | 状态 |
| --- | --- |
| `01-empty.png` | 没有提案 |
| `02-running.png` | 评测中 |
| `03-pass-needs-confirmation.png` | 评测通过、等待人工确认 |
| `03b-evidence-checks.png` | 校验标签页 |
| `04-fail.png` | 评测不通过 |
| `05-waiting-approval.png` | 等待批准（validated） |
| `05b-waiting-canary.png` | 等待灰度（approved） |
| `06-canary.png` | 灰度进行中（2/5） |
| `07-active.png` | 正式生效 |
| `08-rolled-back.png` | 已回滚 |
| `09-responsive-1024x700.png` | 窄窗口 1024×700 |
| `10-responsive-800x500.png` | 窄窗口 800×500 |

`11-real-workspace.png` 为真实 `workspace/` 数据下的主窗口截图，需在有该工作区的开发机上手动抓取。

重新生成：

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python scripts/capture_evolution_screens.py
```
