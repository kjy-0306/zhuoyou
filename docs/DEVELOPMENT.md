# 桌由共同開發

kjy-0306 與 AllenZhuang 共同維護桌由的公開 GitHub 儲存庫 [kjy-0306/zhuoyou](https://github.com/kjy-0306/zhuoyou)。日常程式開發記錄在 GitHub，營運規劃與設計決策見 [專案備忘錄](PROJECT_MEMO.md)。

## 本機開發

第一次取得公開專案（接受協作邀請後即可共同提交改動）：

```bash
git clone https://github.com/kjy-0306/zhuoyou.git
cd zhuoyou
```

需要 Python 3.10 以上。Windows 可雙擊 `start-zhuoyou.cmd`，或在終端機執行 `py demo.py --open`。macOS 或 Linux 可執行 `python3 demo.py` 後，開啟 `http://127.0.0.1:8000/`，管理後台為 `/admin`。每位協作者使用自己的本機測試設定與資料庫。

## 每輪開發流程

1. 查看 GitHub [Issues](https://github.com/kjy-0306/zhuoyou/issues) 與 [Pull Requests](https://github.com/kjy-0306/zhuoyou/pulls)，先處理已提出的問題並避開他人正在開發的內容。
2. 從最新版 `main` 建立有意義名稱的開發分支，完成一組明確的改進。
3. 執行 `python -m unittest discover -s tests -v`（Windows 亦可用 `py`、macOS 或 Linux 可用 `python3`），重現受影響的顧客或店主流程。
4. 提交改動並開 Pull Request，描述為何修改、修改內容、測試結果及人工驗收項目。GitHub Actions 執行回歸測試後，由專案負責人或協作者檢視並合併。
5. 合併後更新各自的 `main`。後續開發以 GitHub 上的最新版本繼續。

## 目前開發優先順序

| 優先順序 | 工作 | 驗收重點 |
|---|---|---|
| 1 | 預約、付款查核與入場流程穩定性 | 無重複預約或重複核銷、付款狀態與入口權限一致、異常狀態能恢復。 |
| 2 | 手機版顧客操作與訂單提示 | 選桌、試算、匯款、訂單查詢、錯誤提示與跨日預約易理解。 |
| 3 | 店主管理後台 | 能快速查看待核對訂單、付款與實到紀錄，以及取消和追加款項處理情況。 |
| 4 | 正式營運前的部署準備 | 確認營運規則、備份和還原方式、正式環境資料保護與操作手冊。 |
| 5 | LINE、銀行入帳及實體門禁 | 依選定服務與設備的文件設計、測試，實際串接、開門和部署須經負責人確認。 |

## 持續迭代

每天的網站開發排程選擇可驗證的小幅改善，依上述順序或共同確認的 Issue 處理。沿用既有 Python、SQLite 原型，修正以維持既有行為和實際需求為準。每輪完成的修改以 PR 提交，測試結果及待確認事項記錄在 PR 內，避免反覆建立內容相同的 PR。若已有重疊的工作，優先檢查現有 PR，等待審閱或轉向可獨立進行的改進。

一律使用測試資料進行開發和驗證。個資、資料庫、真實收款資料、門禁密碼和 API 金鑰留在應用程式設定或本機環境，按 [AGENTS.md](../AGENTS.md) 的現有規則處理。
