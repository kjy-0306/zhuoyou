# 桌由線上測試版

在 Render 建立 Blueprint，選擇含 `render.yaml` 的部署分支，確認計畫只包含一個 Free Web Service。部署完成後，以 Render 發配的 HTTPS 網址開啟測試版。

- 顧客測試帳號為 `guest`，密碼在 Render 服務的 Environment 頁面查看，變數名稱為 `ZHUOYOU_PREVIEW_PASSWORD`。只分享給參與驗收的人。
- 進入 `/admin` 後，使用 `ZHUOYOU_PREVIEW_ADMIN_PASSWORD` 登入店主後台。此密碼由店主保管。
- 使用假姓名、測試手機號碼和合成匯款憑證。以「模擬金流成功通知」確認測試付款。
- 每次啟動建立獨立的暫存資料庫。測試訂單會隨休眠、重啟或重新部署清除。

日後可繼續修改介面。將通過驗收的版本更新至部署分支後，在同一個 Render 服務選擇 Manual Deploy，原本的網址可繼續使用。
