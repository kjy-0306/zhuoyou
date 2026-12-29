# 公開首頁維護

[桌由公開首頁](https://zhuoyou-wetk.onrender.com/) 目前公告籌備資訊。若開放日期、店址或收費已由負責人確認，可透過 PR 更新 `public-site/index.html` 的公告及搜尋摘要。發布前請從免登入的瀏覽器核對文字與手機版面。

## 重建與發布

在 Render 開啟網址為 `zhuoyou-wetk.onrender.com` 的 **Static Site**。如需重新建立服務，使用下列設定。若取得新網址，先更新首頁的 canonical、`og:url` 和結構化資料，以及 `robots.txt` 的 Sitemap 和 `sitemap.xml` 的首頁網址。保留原服務直到新站驗證完成。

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

開啟 `http://127.0.0.1:8000/`，確認首頁、圖片、樣式、`/robots.txt` 和 `/sitemap.xml` 可讀取。測完按 Ctrl+C 停止伺服器。示意圖的原檔在 `frontend/lounge.png`，發布資料夾中的複本由建置產生。

要手動發布已審查的版本，在 Render 的 **Deploys** 頁選 **Manual Deploy → Deploy a specific commit** 並指定該 Git SHA。指定提交會停用自動部署。部署顯示 **Live** 後，從免登入的網路環境確認這五個資源皆回傳 HTTPS 200：

```powershell
$publicUrl = 'https://zhuoyou-wetk.onrender.com'
foreach ($publicPath in '/', '/site.css', '/lounge.png', '/robots.txt', '/sitemap.xml') {
    curl.exe --fail --silent --show-error --output NUL --write-out "%{http_code} $publicPath`n" "$publicUrl$publicPath"
}
```

另請核對首頁公告、canonical 和 sitemap 的首頁網址，以及 `robots.txt` 可爬取首頁並列出 sitemap。記錄 Git SHA、Render 部署結果及查核時間。 [Render 部署文件](https://render.com/docs/deploys#manual-deploys)

## 回復發布

1. 在既有公開站的 Render **Deploys** 頁，找到上一個通過公開查核的部署，確認其 Git SHA。
2. 若該部署提供 **Rollback**，選取它並確認。若舊產物已超出保留範圍，使用 **Deploy a specific commit** 重新建置同一個已驗證的 SHA。
3. 回復後重跑五個 HTTPS 查核，並核對公告及索引設定。回復會停用自動部署，且會沿用目前的網域、靜態站回應標頭和轉址規則。若故障涉及這些設定，應分別查核。確認修正後的版本通過公開查核，再視維護需要恢復自動部署。 [Render 回復文件](https://render.com/docs/rollbacks)
