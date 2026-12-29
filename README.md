# Clash of Clans Farm Assistant

Hệ thống hỗ trợ tối ưu hóa và theo dõi **Farm Clash of Clans** chạy trực tiếp trên hệ sinh thái **GitHub Actions + GitHub Pages**, kết hợp **Computer Vision (OpenCV + OCR/Template Matching)** và **Official Clash of Clans API**.

## Tính năng chính

1. **Đọc chỉ số tài nguyên (HUD Loot OCR & Multi-Template Matching)**
   - Tự động tách vùng *Available Loot* góc trên bên trái màn hình (tương thích tỷ lệ `16:9` đến màn hình dài `20:9` / `21:9`).
   - Lọc chữ số trắng có viền đen đặc trưng của Clash of Clans, kết hợp **Tesseract OCR** và **OpenCV Connected-Component Digit Template Matching (`0–9`)**.
   - Bộ lọc ngưỡng linh hoạt theo 3 chế độ:
     - `OR`: Đạt ngưỡng Gold **hoặc** ngưỡng Elixir (tối ưu khi săn Dead Base).
     - `COMBINED`: Tổng `(Gold + Elixir)` đạt ngưỡng cộng gộp kèm Dark Elixir.
     - `AND`: Đạt đồng thời cả 3 ngưỡng Gold, Elixir và Dark Elixir.

2. **Nhận diện mỏ đầy vòng ngoài — Dead Base Detection (OpenCV)**
   - Phân tích không gian hình thoi isometric để tách **vòng mỏ ngoài (`outer_ring`)** khỏi **vùng kho trung tâm (`inner_core`)** và loại bỏ các góc HUD.
   - Phân đoạn màu HSV + kiểm tra tương phản khung gỗ để đếm số **mỏ Elixir đầy** (bình kính hồng/đỏ tươi) và **mỏ Gold đầy** (xe quặng vàng rực), chấm điểm Dead Base (`0–100`) và đưa ra khuyến nghị:
     - `ATTACK_DEAD_BASE`: Đủ ngưỡng Loot + Mỏ ngoài đầy (chỉ cần thả Sneaky Goblins / Barch vòng ngoài).
     - `ATTACK_ACTIVE_HIGH_LOOT`: Đủ ngưỡng Loot nhưng tài nguyên nằm trong kho chính (cần Jump Spell / Wall Breaker).
     - `SKIP_LOW_LOOT`: Bỏ qua (bấm Next).

3. **Đồng bộ tự động qua GitHub Actions & Official Clash of Clans API**
   - Workflow `.github/workflows/farm-sync.yml` chạy định kỳ mỗi **30 phút** (hoặc kích hoạt thủ công qua nút *Run workflow*).
   - Theo dõi tốc độ farm thực tế thông qua độ chênh lệch thành tựu `Gold Grab`, `Elixir Escapade` và `Heroic Heist`.
   - Khuyến nghị **vùng cúp Dead Base tối ưu** theo từng cấp Town Hall (`TH7` – `TH17`), ước tính số trận/ca farm cần thiết và hỗ trợ gửi báo cáo tự động về **Discord / Telegram**.

4. **Web Dashboard trực quan trên GitHub Pages (`docs/`)**
   - Tích hợp sẵn engine phân tích ảnh ngay trên trình duyệt (kéo thả hoặc dán `Ctrl+V` ảnh chụp màn hình để nhận diện mỏ đầy & đọc số Loot tức thì mà không cần máy chủ backend).
   - Hiển thị biểu đồ tốc độ farm và bộ tính lịch nâng cấp.

---

## Hướng dẫn cấu hình GitHub Actions (Official CoC API)

Vì API chính thức của Supercell (`developer.clashofclans.com`) yêu cầu khai báo IP tĩnh trong khi GitHub Actions runner dùng IP động, dự án hỗ trợ **2 cách kết nối chuẩn**:

### Cách 1 (Khuyên dùng): Sử dụng RoyaleAPI Static IP Proxy

1. Đăng nhập vào [developer.clashofclans.com](https://developer.clashofclans.com) và tạo một API Key mới.
2. Tại mục **Allowed IP Addresses**, nhập IP tĩnh của RoyaleAPI Proxy:
   ```text
   45.79.218.79
   ```
3. Vào repository trên GitHub &rarr; **Settings** &rarr; **Secrets and variables** &rarr; **Actions** &rarr; **New repository secret** và thêm:
   - `COC_PLAYER_TAG`: Tag làng của bạn (ví dụ `#2PP`)
   - `COC_API_TOKEN`: Chuỗi token vừa tạo
   - `COC_USE_ROYALEAPI_PROXY`: `true`

### Cách 2: Tự động xoay khóa theo IP động của Runner

Nếu muốn gọi thẳng tới `api.clashofclans.com` mà không qua proxy, hãy thêm 3 Secrets:
- `COC_PLAYER_TAG`: Tag làng của bạn
- `COC_DEV_EMAIL`: Email tài khoản `developer.clashofclans.com`
- `COC_DEV_PASSWORD`: Mật khẩu tài khoản `developer.clashofclans.com`

### Tùy chọn thông báo Discord / Telegram

Thêm các Secrets sau nếu muốn nhận báo cáo sau mỗi phiên đồng bộ:
- `DISCORD_WEBHOOK_URL`
- `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID`

---

## Kích hoạt GitHub Pages

1. Vào **Settings** &rarr; **Pages** trên repository GitHub.
2. Tại mục **Build and deployment** &rarr; **Source**, chọn **GitHub Actions**.
3. Workflow `Deploy Dashboard to GitHub Pages` sẽ tự động xuất bản thư mục `docs/`.
   > *Lưu ý:* Với **Private Repository**, tính năng GitHub Pages yêu cầu tài khoản có gói *GitHub Pro / GitHub Student Developer Pack*. Nếu dùng gói *GitHub Free*, bạn có thể xem Dashboard cục bộ hoặc chuyển repo sang *Public* khi muốn truy cập qua URL `github.io`.

---

## Sử dụng trên máy cá nhân (Python CLI)

```bash
# Cài đặt thư viện
pip install -r requirements.txt

# Chạy bộ kiểm thử tự động
pytest -v

# Phân tích một ảnh chụp làng và xuất ảnh đóng khung mỏ đầy
PYTHONPATH=src python -m coc_farm.cli analyze docs/data/samples/sample_dead_base.png \
  --min-gold 650000 \
  --min-elixir 650000 \
  --min-dark 5000 \
  --mode OR \
  --output-image result_annotated.png

# Chạy thử Dashboard Web tại máy cục bộ
python -m http.server -d docs 8000
```
