import time
from google import genai
from google.genai import types
from app.core.config import settings

client = genai.Client(api_key=settings.GEMINI_API_KEY)
print(f"Probing model: {settings.GEMINI_IMAGE_MODEL}")
t0 = time.time()
try:
    r = client.models.generate_content(
        model=settings.GEMINI_IMAGE_MODEL,
        contents=["A simple architectural floor plan, top-down view, 3 rooms (kitchen, bedroom, bathroom), black vector lines on white background, technical blueprint style."],
        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
    )
    img_bytes = 0
    for cand in r.candidates or []:
        for part in cand.content.parts or []:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                img_bytes = len(inline.data)
    print(f"SUCCESS in {time.time()-t0:.1f}s — got {img_bytes:,} image bytes")
except Exception as e:
    print(f"FAILED in {time.time()-t0:.1f}s")
    print(f"  type: {type(e).__name__}")
    print(str(e)[:1500])
