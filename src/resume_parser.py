import io
import logging
from pathlib import Path

logger = logging.getLogger(__name__)
# pdfminer's debug log repeats the whole document; keep resume text out of logs.
logging.getLogger("pdfminer").setLevel(logging.WARNING)


class ResumeParseError(RuntimeError):
    """The file could not be read; the message is safe to show to the person."""


class ResumeParser:
    """Parses resume files in PDF, JPG, JPEG, PNG, and SVG formats."""

    SUPPORTED = {".pdf", ".jpg", ".jpeg", ".png", ".svg"}

    def parse(self, file_path: str) -> str:
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Resume file not found: {file_path}")
        return self.parse_bytes(path.read_bytes(), path.suffix)

    def parse_bytes(self, data: bytes, ext: str) -> str:
        """Parse an upload held in memory; nothing is written by this class.
        (The OCR tools make their own short-lived temp files and delete them.)"""
        ext = ext.lower()
        if ext not in self.SUPPORTED:
            raise ValueError(
                f"Unsupported format '{ext}'. Supported: {', '.join(sorted(self.SUPPORTED))}"
            )

        logger.info(f"Parsing resume (format: {ext})")

        if ext == ".pdf":
            return self._parse_pdf(data)
        elif ext == ".svg":
            return self._parse_svg(data)
        else:
            return self._parse_image(data)

    def _parse_pdf(self, data: bytes) -> str:
        try:
            import pdfplumber
        except ImportError:
            raise ImportError("pdfplumber is required: pip install pdfplumber")

        text_parts = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                text = page.extract_text(x_tolerance=3, y_tolerance=3)
                if text:
                    text_parts.append(text)

                # Also extract tables if present
                tables = page.extract_tables()
                for table in tables:
                    for row in table:
                        if row:
                            row_text = " | ".join(cell or "" for cell in row)
                            text_parts.append(row_text)

        if not text_parts:
            logger.warning("No text extracted from PDF; attempting OCR fallback")
            return self._pdf_ocr_fallback(data)

        # Some fonts give bullets no Unicode mapping; pdfplumber shows "(cid:127)".
        return "\n".join(text_parts).replace("(cid:127)", "•")

    def _pdf_ocr_fallback(self, data: bytes) -> str:
        """Convert PDF pages to images and OCR them."""
        try:
            from pdf2image import convert_from_bytes
        except ImportError:
            raise ResumeParseError(
                "This PDF has no text layer (it looks scanned) and pdf2image is not "
                "installed. Run: pip install pdf2image (and install poppler).")

        try:
            images = convert_from_bytes(data, dpi=300)
        except Exception as e:
            raise ResumeParseError(
                "This PDF has no text layer (it looks scanned) and it could not be "
                "rendered for OCR. Check that poppler is installed "
                f"(macOS: brew install poppler; Debian: apt install poppler-utils). "
                f"[{type(e).__name__}]")
        return "\n".join(self._ocr_image(img) for img in images)

    def _parse_svg(self, data: bytes) -> str:
        """Convert SVG to PNG then OCR."""
        try:
            import cairosvg
        except ImportError:
            raise ImportError("cairosvg is required for SVG: pip install cairosvg")

        try:
            from PIL import Image
        except ImportError:
            raise ImportError("Pillow is required: pip install Pillow")

        png_bytes = cairosvg.svg2png(bytestring=data, dpi=300)
        img = Image.open(io.BytesIO(png_bytes))
        return self._ocr_image(img)

    def _parse_image(self, data: bytes) -> str:
        try:
            from PIL import Image
        except ImportError:
            raise ImportError("Pillow is required: pip install Pillow")

        img = Image.open(io.BytesIO(data))
        return self._ocr_image(img)

    def _ocr_image(self, img) -> str:
        try:
            import pytesseract
            from PIL import ImageFilter, ImageEnhance
        except ImportError:
            raise ImportError(
                "pytesseract and Pillow are required for image OCR: "
                "pip install pytesseract Pillow"
            )

        # Preprocess for better OCR accuracy
        img = img.convert("L")  # grayscale
        img = img.filter(ImageFilter.SHARPEN)
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2.0)

        config = "--oem 3 --psm 6 -c preserve_interword_spaces=1"
        try:
            text = pytesseract.image_to_string(img, config=config)
        except pytesseract.TesseractNotFoundError:
            raise ResumeParseError(
                "Reading images needs Tesseract OCR "
                "(macOS: brew install tesseract; Debian: apt install tesseract-ocr).")
        return text.strip()
