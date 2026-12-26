# 🇻🇳 Tra Cứu Mã Số Thuế (MST) Việt Nam — `vn-tax-lookup`

[![Python Version](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com/)
[![Code Style: Black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

**`vn-tax-lookup`** là thư viện Python, CLI tool và Web Server độc lập cho phép tra cứu thông tin **Mã Số Thuế (MST)** của **Doanh Nghiệp**, **Hộ Kinh Doanh** và **Cá Nhân** tại Việt Nam.

Dự án sử dụng cơ chế **Multi-Provider Fallback Chain** đa tầng kết hợp xử lý giải mã CAPTCHA tự động qua OCR để bảo đảm tốc độ phản hồi nhanh nhất và tỷ lệ tra cứu thành công cao nhất.

---

## 🌟 Tính Năng Nổi Bật

- 🚀 **Multi-Provider Fallback**:
  - **Doanh Nghiệp (10 hoặc 13 số)**: VietQR API -> Esgoo API -> API Public Tổng cục Thuế (`hoadondientu.gdt.gov.vn`) -> Form Tổng cục Thuế (`mstdn.jsp` + OCR Captcha). Mã chi nhánh 13 số được gửi dạng `xxxxxxxxxx-xxx`.
  - **Cá Nhân & Hộ Kinh Doanh (12 số CCCD theo TT86/2024/TT-BTC)**: API Public Tổng cục Thuế (`hoadondientu.gdt.gov.vn`) -> Form `mstcn.jsp` Tổng cục Thuế. Mã 12 số gửi ở trường `mst`. Form này cần lệnh `curl` trên PATH (Windows 10 có sẵn `curl.exe`; image Docker cài `curl`) và gói OCR.
  - **Thử lại MST HKD 10 số cũ**: Tự động tra lại sổ cá nhân khi mã 10 số không tìm thấy ở sổ doanh nghiệp kèm gợi ý.
- 🔒 **Bảo Vệ IP & Chịu Lỗi High Availability**:
  - Tự động ngắt mạch (Circuit Breaker) chống WAF Tổng cục Thuế block IP.
  - Tích hợp chứng chỉ TLS Intermediate (`GlobalSign RSA OV SSL CA 2018`) giúp gọi Tổng cục Thuế ổn định trên Docker/Linux containers.
- ⚡ **Bộ Đệm In-Memory TTL Nâng Cao**:
  - Cache Doanh nghiệp: 24 giờ.
  - Cache Cá nhân / HKD: 4 giờ (Kết quả lưu tạm trong RAM; đơn vị triển khai tự chịu trách nhiệm cấu hình thời gian lưu và tuân thủ các quy định bảo vệ dữ liệu cá nhân theo pháp luật áp dụng).
  - Cache Kết quả Không tìm thấy: 15 phút.
  - Lỗi kết nối / Provider Outage: Không cache.
- 💻 **Đa Dạng Phương Thức Sử Dụng**:
  - **Python API**: Cài đặt & `import` trực tiếp vào project Python.
  - **CLI Tool**: Tra cứu nhanh ngay từ Terminal (`vn-tax-lookup 0100109106`).
  - **FastAPI REST Server**: Cung cấp API endpoint `/api/v1/lookup/{tax_code}` cho các ngôn ngữ khác (Node.js, PHP, Go, C#...).
  - **Embedded Web GUI**: Giao diện Web HTML5/Vue 3 + Tailwind CSS hiện đại tích hợp sẵn.

---

## 📦 Cài Đặt

### 1. Cài Đặt Từ Mặc Định (Thư viện + CLI)
```bash
pip install .
```

### 2. Cài Đặt Kèm Web Server (FastAPI + Uvicorn)
```bash
pip install .[web]
```

### 3. Cài Đặt Đầy Đủ (Kèm Giải Mã CAPTCHA OCR ddddocr)
```bash
pip install .[all]
```

Tra cứu cá nhân qua form Tổng cục Thuế cần lệnh `curl` trên PATH và gói OCR ở trên. Đã chạy được với `curl.exe` trên Windows. Trên Linux/Docker, `curl` được truyền kèm CA bundle có chứng chỉ trung gian GlobalSign; đã tra được form thật bằng curl trên Linux (12/2026). Cổng chia tải qua nhiều máy chủ nên một lần tra có thể gửi lại form vài lần, thường mất 2–15 giây. Image Docker có `curl` nhưng chưa cài OCR.

Máy đi qua proxy công ty có CA riêng: đặt `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` hoặc `SSL_CERT_FILE`, CA bundle của form Tổng cục Thuế sẽ dựng từ file đó.

---

## 🚀 Hướng Dẫn Sử Dụng

### 1. Sử Dụng Trong Python Code

```python
from vn_tax_lookup import lookup_tax_code

# Tra cứu mã số thuế doanh nghiệp
result = lookup_tax_code("0100109106")

if result.status == "found":
    print(f"Tên công ty: {result.company_name}")
    print(f"Địa chỉ    : {result.address}")
    print(f"Người ĐĐPL : {result.representative}")
    print(f"Nguồn      : {result.source}")
else:
    print(f"Không tìm thấy: {result.hint}")
```

Tra cứu mã 12 số CCCD / VNeID (Cá nhân & Hộ kinh doanh):
```python
result = lookup_tax_code("079000000001", allow_personal=True)
print(result.company_name, result.source)
```

Sử dụng `TaxLookupService` tùy biến Cache:
```python
from vn_tax_lookup import TaxLookupService, MemoryCache

custom_cache = MemoryCache()
service = TaxLookupService(cache_store=custom_cache)
result = service.lookup("0101245486")
```

---

### 2. Sử Dụng CLI Tool (Dòng Lệnh)

Tra cứu và hiển thị dạng Bảng Terminal:
```bash
vn-tax-lookup 0100109106
```
*Output ví dụ:*
```
============================================================
   KẾT QUẢ TRA CỨU MÃ SỐ THUẾ VIỆT NAM
============================================================
 Mã Số Thuế  : 0100109106
 Trạng thái  : ✓ ĐÃ TÌM THẤY
 Tên Đơn Vị  : TẬP ĐOÀN CÔNG NGHIỆP - VIỄN THÔNG QUÂN ĐỘI
 Địa Chỉ     : Số 5, Phố Nguyễn Hữu An, Phường Cầu Giấy, TP Hà Nội
 Tình Trạng  : NNT đang hoạt động
 Nguồn Dữ Liệu: VIETQR
 Loại MST    : Doanh nghiệp / Tổ chức
============================================================
```

Xuất kết quả dạng JSON:
```bash
vn-tax-lookup 0100109106 --json
```

Khởi chạy Web Server:
```bash
vn-tax-lookup serve --port 8000
```

---

### 3. Sử Dụng FastAPI REST API & Web Dashboard

Chạy server bằng lệnh CLI:
```bash
python -m vn_tax_lookup serve --host 0.0.0.0 --port 8000
```
Hoặc qua Uvicorn:
```bash
uvicorn vn_tax_lookup.web.app:app --host 0.0.0.0 --port 8000
```

- 🌐 **Web Dashboard (Giao diện Web)**: Truy cập `http://localhost:8000/`
- 📑 **Swagger API Docs**: Truy cập `http://localhost:8000/docs`

#### REST API Endpoints:
- `GET /api/v1/lookup/{tax_code}`
- `POST /api/v1/lookup` (Payload: `{"tax_code": "0100109106", "allow_personal": true}`)

---

### 4. Chạy Qua Docker Container

```bash
docker build -t vn-tax-lookup .
docker run -d -p 8000:8000 --name tax-lookup vn-tax-lookup
```

---

## 🧪 Đơn Vị Kiểm Thử (Pytest)

Chạy toàn bộ bộ test tự động:
```bash
pytest tests/
```

---

## 📄 Giấy Phép & Tác Giả

- **License**: [MIT License](LICENSE)
- **Tác giả chính**: **Hoàng Anh Minh** ([anhminh0612@heavyduty.vn](mailto:anhminh0612@heavyduty.vn))
- **Tài trợ & Phát triển bởi**: **HOANG NGAN HEAVY DUTY CO., LTD** & Open Source Contributors.
