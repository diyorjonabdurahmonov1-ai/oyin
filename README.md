# Qirol Shahar

GTA uslubidagi 3D ochiq dunyo, onlayn o'yinchilar va PUBG kabi yaqinlikdagi ovozli chat.
Serversiz: brauzerlar bir-biriga to'g'ridan-to'g'ri ulanadi (WebRTC, PeerJS).

## GitHub Pages ga joylash
1. GitHub da yangi repo yarating (masalan `qirol-shahar`), Public.
2. `index.html` va `.nojekyll` fayllarini repoga yuklang.
3. Repo Settings, Pages, Source: `Deploy from a branch`, Branch: `main` / `(root)`, Save.
4. 1-2 daqiqadan keyin manzil chiqadi: `https://<laqabingiz>.github.io/qirol-shahar/`

## O'ynash
- Sahifani oching, laqab yozing, "O'YINNI BOSHLASH" ni bosing, mikrofon ruxsatini bering.
- Do'stlar bitta xonaga kirishi uchun menyudagi "HAVOLA" tugmasi bilan havolani yuboring (`#xona` qismi bilan).
- `V` tugmasini bosib turib gapiring. Ovoz faqat ~3 metr ichidagi o'yinchilarga eshitiladi.

## Cheklovlar
- Mesh ulanish: bir xonada ~6-8 kishigacha yaxshi ishlaydi. Ko'p bo'lsa, xona kodini o'zgartirib guruhlarga bo'ling.
- Xona egasi (birinchi kirgan) chiqib ketsa, mavjud o'yinchilar bog'langan holda qoladi, lekin yangi kirganlar alohida guruh bo'lib qolishi mumkin.
- Ba'zi tarmoqlarda (qattiq NAT, korporativ) to'g'ridan-to'g'ri ulanish bo'lmasligi mumkin, buning uchun TURN server kerak.
- Mikrofon faqat HTTPS da ishlaydi (GitHub Pages HTTPS beradi).
