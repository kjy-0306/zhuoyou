# 桌由線上測試版

在 Render 建立 Blueprint，選擇含 `render.yaml` 的部署分支，確認計畫只包含一個 Free Web Service。部署完成後，以 Render 發配的 HTTPS 網址開啟測試版。

- 顧客測試帳號為 `guest`，密碼在 Render 服務的 Environment 頁面查看，變數名稱為 `ZHUOYOU_PREVIEW_PASSWORD`。只分享給參與驗收的人。
- 進入 `/admin` 後，使用 `ZHUOYOU_PREVIEW_ADMIN_PASSWORD` 登入店主後台。此密碼由店主保管。
- 使用假姓名、測試手機號碼和合成匯款憑證。以「模擬金流成功通知」確認測試付款。
- 每次啟動建立獨立的暫存資料庫。測試訂單會隨休眠、重啟或重新部署清除。

日後可繼續修改介面。將通過驗收的版本更新至部署分支後，在同一個 Render 服務選擇 Manual Deploy，原本的網址可繼續使用。

## 核對線上驗收版本

先在獨立工作樹切到待驗收的提交。用該測試服務的 HTTPS 網址執行下列命令，確認線上服務正在執行該提交，再登入並繼續預約與模擬付款。健康檢查會使用 Render 提供的公開 Git 提交編號。 [Render 內建環境變數](https://render.com/docs/environment-variables#render_git_commit)

```powershell
$expected = git rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw '讀取待驗收的 Git 提交失敗' }
$previewUrl = (Read-Host '輸入 Render 配發的測試站 HTTPS 網址').Trim().TrimEnd('/')
if ($previewUrl -notmatch '^https://[a-z0-9-]+\.onrender\.com$') {
    throw '請輸入 Render 配發給測試站的完整 HTTPS 網址'
}
$health = Invoke-WebRequest -UseBasicParsing -Uri "$previewUrl/healthz" -TimeoutSec 90
if ($health.StatusCode -ne 200 -or [string]$health.Headers['X-Zhuoyou-Revision'] -ne $expected) {
    throw '線上版本查核失敗。請查看 Render 的 Deploys 頁並核對部署提交。'
}
if ([string]$health.Headers['X-Robots-Tag'] -ne 'noindex') {
    throw '驗收站健康檢查缺少禁止索引標頭。'
}
$expected
```

驗收站的應用程式回應均帶有 `X-Robots-Tag: noindex`，包含可公開讀取的健康檢查。首頁仍應在未登入時回傳 401。驗收紀錄寫入查核時間、測試站網址、提交 SHA，以及合成預約與模擬付款結果。訂單存取連結、登入資訊和匯款憑證留在受控環境。 [Google 索引標頭說明](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag)

## 查核匯款憑證的存取權限

在測試站以合成訂單上傳自行製作的測試圖片。以管理員登入並開啟該次匯款回報的憑證，確認圖片正確，且網路面板顯示 `Cache-Control: no-store`。在已通過訪客登入、尚無後台工作階段的瀏覽器開啟同一個憑證網址，應只看到後台登入表單。再用全新且未登入的瀏覽器工作階段查核，應要求輸入預覽站的訪客憑證。記錄各權限的結果即可。
