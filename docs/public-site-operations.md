# 公開首頁維護

[桌由公開首頁](https://zhuoyou-wetk.onrender.com/) 目前公告籌備資訊。若開放日期、店址或收費已由負責人確認，可透過 PR 更新 `public-site/index.html` 的公告及搜尋摘要。發布前請從免登入的瀏覽器核對文字與手機版面。

## 重建與發布

在 Render 開啟網址為 `zhuoyou-wetk.onrender.com` 的 **Static Site**。如需重新建立服務，使用下列設定。若取得新網址，先更新首頁的 canonical、`og:url` 和結構化資料，以及 `robots.txt` 的 Sitemap、`sitemap.xml` 和 `.github/workflows/public-site.yml` 的公開首頁網址。保留原服務直到新站驗證完成。

| 設定 | 值 |
| --- | --- |
| Repository | `kjy-0306/zhuoyou` |
| Branch | `feat/public-zhuoyou-site`。PR #32 合併後，確認 `main` 含 `public-site/`，再切換發布分支。 |
| Root Directory | 留空，從儲存庫根目錄執行。 |
| Build Command | `cp frontend/lounge.png public-site/lounge.png` |
| Publish Directory | `public-site` |

公開檔案放在 `public-site/`。訂單、SQLite 資料庫及管理員設定留在隔離的預約服務。Render 的靜態站使用工作區的傳輸量與建置分鐘數，定期在 Dashboard 檢查用量。 [Render 靜態站文件](https://render.com/docs/static-sites)

在獨立工作樹切到要驗證的提交。Windows 可從儲存庫根目錄執行：

```powershell
Copy-Item -LiteralPath frontend/lounge.png -Destination public-site/lounge.png
py -m http.server 8000 --bind 127.0.0.1 --directory public-site
```

開啟 `http://127.0.0.1:8000/`，確認首頁、圖片、樣式、`/robots.txt` 和 `/sitemap.xml` 可讀取。測完按 Ctrl+C 停止伺服器。首頁優先載入 `public-site/lounge.webp`。建置時會複製 `frontend/lounge.png` 供舊版瀏覽器使用。更換示意圖時，請在同一支 PR 更新兩種格式，並在瀏覽器確認圖片尺寸和裁切。

要手動發布已審查的版本，在 Render 的 **Deploys** 頁選 **Manual Deploy → Deploy a specific commit** 並指定該 Git SHA。指定提交會停用自動部署。部署顯示 **Live** 後，使用下列其中一種方式驗收。 [Render 部署文件](https://render.com/docs/deploys#manual-deploys)

- 合併 PR #32 後，有儲存庫寫入權限的維護者可在 GitHub 的 **Actions → Public site checks → Run workflow** 選擇 `main`，輸入 Render 顯示的完整發布 SHA。工作流程會使用 `main` 的驗收程式，以指定提交的公開檔案比對線上站，並保留執行紀錄。 [GitHub 手動執行工作流程](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
- 也可從免登入的網路環境，在該版本的獨立工作樹執行以下指令。

```powershell
$env:ZHUOYOU_PUBLIC_SITE_URL = 'https://zhuoyou-wetk.onrender.com/'
try {
    py -m unittest discover -s tests -p test_public_site.py -v
} finally {
    Remove-Item Env:ZHUOYOU_PUBLIC_SITE_URL
}
```

驗收會核對 HTTP 轉址、HTTPS 公開檔案、首頁與索引相關檔案的 `Content-Type`、上線文字檔是否符合該提交、圖片格式、首頁索引標頭，以及 `/admin` 和 `/.env` 是否回傳 404。在瀏覽器核對首頁公告與圖片顯示，記錄 Git SHA、Render 部署結果及查核時間。有使用 GitHub Actions 時一併記錄執行連結。

## 回復發布

1. 在既有公開站的 Render **Deploys** 頁，找到上一個通過公開查核的部署，確認其 Git SHA。
2. 若該部署提供 **Rollback**，選取它並確認。若舊產物已超出保留範圍，使用 **Deploy a specific commit** 重新建置同一個已驗證的 SHA。
3. 回復後，以回復版本的 SHA 重跑部署驗收，並核對公告及索引設定。若回復版本早於驗收程式，請使用 GitHub Actions 驗收。回復會停用自動部署，且會沿用目前的網域、靜態站回應標頭和轉址規則。若故障涉及這些設定，應分別查核。確認修正後的版本通過公開查核，再視維護需要恢復自動部署。 [Render 回復文件](https://render.com/docs/rollbacks)

## Google 搜尋索引

1. 在店方長期管理的 Google 帳號中開啟 Search Console，選擇既有的 `https://zhuoyou-wetk.onrender.com/` 網址前置字元資源。若尚無資源，使用這個完整 HTTPS 網址新增，選擇 HTML 標記驗證。把 Google 提供的 `google-site-verification` 標記加到 `public-site/index.html` 的 `<head>`，沿用公開首頁的 PR 審查與發布流程。先在免登入的首頁原始碼確認標記已上線，再按「驗證」。後續發布及回復也須保留現任所有者的標記，以供 Google 定期複查。 [Google 網站所有權驗證](https://support.google.com/webmasters/answer/9008080)
2. 由已驗證的所有者在「Sitemap」提交 `https://zhuoyou-wetk.onrender.com/sitemap.xml`，並查看處理狀態。此資源及 sitemap 僅涵蓋公開首頁。 [Google Sitemap 報表](https://support.google.com/webmasters/answer/7451001)
3. 在「網址審查」輸入首頁網址。先測試即時網址是否可供 Google 存取，通過後可要求建立索引。稍後再查看索引結果及 Google 選定的標準網址。記錄查核時間、發布的 Git SHA、sitemap 狀態、首頁索引狀態及 Google 選定的標準網址。以索引報告顯示首頁已收錄且標準網址相符作為驗收證據。即時測試通過和 sitemap 處理成功只證明抓取條件，Google 的收錄時間由 Google 決定。 [Google 網址審查工具](https://support.google.com/webmasters/answer/9012289)

公開網域變更時，先依發布流程更新搜尋網址設定，再為新網址確認相應的 Search Console 資源與所有權，重新提交 sitemap 並核對索引。協作者的存取權限由店方透過 Search Console 管理。
