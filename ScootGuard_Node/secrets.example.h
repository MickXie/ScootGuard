// 複製這個檔案成 secrets.h 再填入，secrets.h 不會被上傳到 GitHub。
#pragma once

// Wi-Fi：ESP32-S3 只支援 2.4GHz。留空字串 = 離線展示模式（不連網，但照樣播語音）
#define WIFI_SSID ""
#define WIFI_PASS ""

// oneM2M IN-CSE 所在電腦（跑 ACME CSE 的那台）在同一個 Wi-Fi 下的 IP
// macOS 查詢：ipconfig getifaddr en0
#define CSE_HOST "192.168.1.100"
#define CSE_PORT 8080

// 選填：電腦名稱（macOS 查詢：scutil --get LocalHostName）。換場地、IP 變了也能自動找到平台
#define CSE_MDNS ""

// 選填：第二組 Wi-Fi（例如教室），第一組連不上會自動改用這組
#define WIFI_SSID2 ""
#define WIFI_PASS2 ""
