"""CLI interface for vn-tax-lookup."""
import sys
import json
import argparse
from vn_tax_lookup import (
    lookup_tax_code,
    __version__,
    STATUS_FOUND,
    STATUS_PROVIDER_ERROR,
    HINT_LEGACY_PERSONAL,
)

HINT_TEXT = {
    HINT_LEGACY_PERSONAL: 'Có thể là MST hộ kinh doanh cũ 10 số, thử tra bằng CCCD 12 số của chủ hộ',
}


def print_result_table(result) -> None:
    """Print readable terminal output."""
    if result.status == STATUS_FOUND:
        status_symbol = "✓ ĐÃ TÌM THẤY"
    elif result.status == STATUS_PROVIDER_ERROR:
        status_symbol = "✗ LỖI NGUỒN TRA CỨU"
    else:
        status_symbol = "✗ KHÔNG TÌM THẤY"
    print("\n" + "=" * 60)
    print("   KẾT QUẢ TRA CỨU MÃ SỐ THUẾ VIỆT NAM")
    print("=" * 60)
    print(f" Mã Số Thuế  : {result.tax_code}")
    print(f" Trạng thái  : {status_symbol}")
    if result.status == STATUS_FOUND:
        print(f" Tên Đơn Vị  : {result.company_name}")
        print(f" Địa Chỉ     : {result.address}")
        if result.representative:
            print(f" Đại Diện PL : {result.representative}")
        if result.tax_status:
            print(f" Tình Trạng  : {result.tax_status}")
        print(f" Nguồn Dữ Liệu: {result.source.upper()}")
        print(f" Loại MST    : {'Cá nhân / HKD' if result.personal_data else 'Doanh nghiệp / Tổ chức'}")
    else:
        if result.hint:
            print(f" Gợi Ý       : {HINT_TEXT.get(result.hint, result.hint)}")
        print(f" Nguồn       : {result.source or 'N/A'}")
    print("=" * 60 + "\n")


def _use_utf8_output() -> None:
    """Avoid UnicodeEncodeError when Windows redirects output as cp1252."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')


def main():
    """CLI entrypoint."""
    _use_utf8_output()
    parser = argparse.ArgumentParser(
        prog="vn-tax-lookup",
        description="Tra cứu Mã Số Thuế (MST) Doanh Nghiệp, HKD & Cá Nhân Việt Nam",
    )
    parser.add_argument(
        "tax_code",
        nargs="?",
        help="Mã số thuế cần tra cứu (10, 12, 13 số) hoặc lệnh 'serve' để chạy Web Server",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Xuất kết quả định dạng JSON",
    )
    parser.add_argument(
        "--no-personal",
        action="store_true",
        help="Không cho phép tra cứu MST cá nhân 12 số",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host cho Web Server (khi dùng lệnh serve, mặc định: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port cho Web Server (khi dùng lệnh serve, mặc định: 8000)",
    )
    parser.add_argument(
        "-v", "--version",
        action="version",
        version=f"%(prog)s v{__version__}",
    )

    args = parser.parse_args()

    if not args.tax_code:
        parser.print_help()
        sys.exit(0)

    if args.tax_code.lower() == "serve":
        try:
            import uvicorn
            from vn_tax_lookup.web.app import app
        except ImportError:
            print("Lỗi: FastAPI và Uvicorn là bắt buộc để chạy Web Server. Hãy cài bằng: pip install vn-tax-lookup[web]")
            sys.exit(1)

        print(f"🚀 Đang khởi chạy VN Tax Lookup Web Server tại http://{args.host}:{args.port}")
        uvicorn.run(app, host=args.host, port=args.port)
        return

    result = lookup_tax_code(args.tax_code, allow_personal=not args.no_personal)

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print_result_table(result)


if __name__ == "__main__":
    main()
