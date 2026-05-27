from app.core.config import settings
from google import genai

client = genai.Client(api_key=settings.GEMINI_API_KEY)
print("Models that support generateContent:")
for m in client.models.list():
    methods = list(getattr(m, "supported_actions", []) or [])
    if "generateContent" in methods or "generate_content" in methods:
        name = m.name
        if "image" in name.lower() or "imagen" in name.lower() or "banana" in name.lower():
            print(f"  IMAGE  -> {name}")
        else:
            print(f"  text   -> {name}")
