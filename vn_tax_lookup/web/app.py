import asyncio
import os
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from vn_tax_lookup import lookup_tax_code, is_personal_code, normalize_tax_code, __version__

app = FastAPI(
    title="VN Tax Lookup API",
    description="API Tra cứu Mã Số Thuế Doanh Nghiệp, HKD & Cá Nhân Việt Nam (VietQR, Esgoo, GDT Public, GDT Captcha)",
    version=__version__,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
INDEX_FILE = os.path.join(STATIC_DIR, "index.html")


class TaxLookupRequest(BaseModel):
    tax_code: str = Field(..., description="Mã số thuế cần tra cứu (10, 12, 13 chữ số)", examples=["0100109106"])
    allow_personal: bool = Field(False, description="Cho phép tra cứu cá nhân / HKD 12 số")


@app.get("/", response_class=HTMLResponse)
async def get_index():
    """Serve embedded modern Web GUI."""
    if os.path.exists(INDEX_FILE):
        return FileResponse(INDEX_FILE, media_type="text/html")
    return HTMLResponse("<h1>VN Tax Lookup API Service is Running!</h1>")


@app.get("/api/v1/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok", "version": __version__}


@app.post("/api/v1/lookup")
async def lookup_post(body: TaxLookupRequest, response: Response):
    """POST endpoint for MST lookup (supports both Business and Personal 12-digit codes)."""
    res = await asyncio.to_thread(
        lookup_tax_code, body.tax_code, body.allow_personal,
    )
    if res.personal_data:
        response.headers["Cache-Control"] = "no-store, private, max-age=0"
    return res.to_dict()


@app.get("/api/v1/lookup/{tax_code}")
async def lookup_get(tax_code: str):
    """GET REST endpoint for Business MST lookup only (10 or 13 digits)."""
    clean_code = normalize_tax_code(tax_code)
    if is_personal_code(clean_code):
        raise HTTPException(
            status_code=400,
            detail=(
                "Tra cứu mã số thuế cá nhân 12 số không được phép sử dụng GET URL để tránh "
                "lưu lại thông tin định danh trong log server. Vui lòng sử dụng POST /api/v1/lookup "
                "với JSON body {'tax_code': '...', 'allow_personal': true}."
            ),
        )
    res = await asyncio.to_thread(lookup_tax_code, clean_code, False)
    return res.to_dict()
