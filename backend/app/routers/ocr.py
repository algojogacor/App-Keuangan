"""
OCR router — receipt scanning via PaddleOCR (lazy-loaded for 512MB RAM).
See ARCHITECTURE.md §7 (OCR Pipeline) and §10 (512MB RAM constraints).
"""
import base64
import gc
import re
import asyncio
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.auth.jwt_guard import get_current_user

router = APIRouter(prefix="/ocr", tags=["ocr"])

# ─── Lazy PaddleOCR Loader ────────────────────────────────────────────────────
# CRITICAL: Do NOT import PaddleOCR at module level.
# It loads ~130MB into RAM on import. See ARCHITECTURE.md §10 Rule 2.

_ocr_engine: Optional[object] = None
_ocr_lock = asyncio.Lock()


async def _get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        async with _ocr_lock:
            if _ocr_engine is None:
                import paddleocr  # deferred import — only on first OCR request
                _ocr_engine = paddleocr.PaddleOCR(
                    use_angle_cls=True,
                    lang="en",
                    use_gpu=False,
                    show_log=False,
                    det_model_dir="./models/det",
                    rec_model_dir="./models/rec",
                    cls_model_dir="./models/cls",
                )
    return _ocr_engine


# ─── Request/Response Models ──────────────────────────────────────────────────

class OcrRequest(BaseModel):
    """
    image_base64: JPEG base64 string.
    MUST have been compressed by compressImageForOcr() on the client.
    Server rejects payloads > 500KB (enforced by middleware in main.py).
    """
    image_base64: str


class OcrLineItem(BaseModel):
    text: str
    confidence: float


class OcrResponse(BaseModel):
    merchant_name: Optional[str]
    transaction_date: Optional[str]
    total_amount: Optional[int]   # INTEGER — IDR full value
    currency: str = "IDR"
    line_items: list[OcrLineItem]
    raw_text: str
    confidence: float             # 0.0–1.0 overall confidence
    flagged_for_review: bool      # True if confidence < 0.8


# ─── Receipt Text Parser ──────────────────────────────────────────────────────

def _parse_receipt(raw_lines: list[tuple[str, float]]) -> dict:
    """
    Extract structured data from raw OCR lines.
    Returns merchant_name, date, total_amount, line_items, overall_confidence.
    """
    texts = [text for text, _ in raw_lines]
    confidences = [conf for _, conf in raw_lines]
    overall_confidence = sum(confidences) / len(confidences) if confidences else 0.0

    raw_text = "\n".join(texts)

    # Merchant name: usually the first 1-2 lines in caps
    merchant_name = None
    for line in texts[:3]:
        if len(line) > 2 and line.upper() == line:
            merchant_name = line.strip()
            break
    if not merchant_name and texts:
        merchant_name = texts[0].strip()

    # Date: look for common date patterns
    date_patterns = [
        r"\d{2}[/-]\d{2}[/-]\d{4}",
        r"\d{4}[/-]\d{2}[/-]\d{2}",
        r"\d{2}\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}",
    ]
    transaction_date = None
    for line in texts:
        for pattern in date_patterns:
            m = re.search(pattern, line, re.IGNORECASE)
            if m:
                transaction_date = m.group(0)
                break
        if transaction_date:
            break

    # Total amount: look for TOTAL/GRAND TOTAL followed by a number
    total_amount = None
    total_keywords = ["GRAND TOTAL", "TOTAL BAYAR", "TOTAL", "AMOUNT DUE", "JUMLAH"]
    for i, line in enumerate(texts):
        upper = line.upper()
        if any(kw in upper for kw in total_keywords):
            # Look for number in this line or the next
            for search_line in [line] + (texts[i+1:i+2] if i+1 < len(texts) else []):
                # Remove thousands separators and extract number
                num_match = re.search(r"[\d.,]+", search_line.replace(" ", ""))
                if num_match:
                    num_str = num_match.group(0)
                    # IDR: remove dots (thousands sep), keep only digits
                    clean = num_str.replace(".", "").replace(",", "")
                    try:
                        val = int(clean)
                        if val > 100:  # sanity check — avoid tax line items
                            total_amount = val
                            break
                    except ValueError:
                        pass
            if total_amount:
                break

    # Line items
    line_items = [
        OcrLineItem(text=text, confidence=conf)
        for text, conf in raw_lines
    ]

    return {
        "merchant_name":     merchant_name,
        "transaction_date":  transaction_date,
        "total_amount":      total_amount,
        "line_items":        line_items,
        "raw_text":          raw_text,
        "confidence":        round(overall_confidence, 4),
        "flagged_for_review": overall_confidence < 0.8,
    }


# ─── Endpoint ─────────────────────────────────────────────────────────────────

@router.post("/process", response_model=OcrResponse)
async def process_receipt(
    body: OcrRequest,
    user: dict = Depends(get_current_user),
):
    """
    Process a compressed receipt image via PaddleOCR.
    Memory: ~130MB peak. Aggressively GC'd after each request (§10 Rule 3).
    """
    import numpy as np
    import cv2

    image_bytes = None
    np_array    = None
    image       = None
    result      = None

    try:
        # Decode base64
        try:
            image_bytes = base64.b64decode(body.image_base64)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid base64 image data")

        # Decode to numpy array
        np_array = np.frombuffer(image_bytes, dtype=np.uint8)
        image = cv2.imdecode(np_array, cv2.IMREAD_COLOR)

        if image is None:
            raise HTTPException(status_code=400, detail="Could not decode image")

        # Run OCR
        ocr = await _get_ocr_engine()
        result = ocr.ocr(image, cls=True)

        # Flatten PaddleOCR result structure: [[[bbox, (text, confidence)], ...], ...]
        raw_lines: list[tuple[str, float]] = []
        if result and result[0]:
            for line in result[0]:
                if line and len(line) >= 2:
                    text_conf = line[1]
                    if isinstance(text_conf, (list, tuple)) and len(text_conf) >= 2:
                        raw_lines.append((str(text_conf[0]), float(text_conf[1])))

        parsed = _parse_receipt(raw_lines)
        return OcrResponse(**parsed)

    finally:
        # MANDATORY: explicit cleanup + GC to reclaim memory immediately (§10 Rule 3)
        del image_bytes, np_array, image, result
        gc.collect()
