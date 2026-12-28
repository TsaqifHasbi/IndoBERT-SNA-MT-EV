import os
import json
from pathlib import Path
from dotenv import load_dotenv
import google.genai as genai

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
api_key = os.getenv("GEMINI_API_KEY", "").strip()
if not api_key:
    raise RuntimeError("Set GEMINI_API_KEY di environment atau file .env terlebih dahulu.")

client = genai.Client(api_key=api_key)

prompt = """Kamu ahli analisis sentimen & Marketing Intelligence Bahasa Indonesia untuk ekosistem Elektrifikasi Kendaraan (EV: Mobil Listrik, Motor Listrik, SPKLU, Baterai, Subsidi EV).

Labeli setiap teks:
- sentiment: "Positif" / "Netral" / "Negatif"
- emotion (PILIH SALAH SATU DARI 9 KATEGORI):
  * Positif: "Percaya", "Antisipasi", "Joy"
  * Negatif: "Jijik", "Takut", "Sedih", "Marah"
  * Netral: "Surprise", "Informatif"
- confidence: 0.0-1.0
- reason: alasan singkat

Output JSON array saja tanpa markdown:
[{"idx":0,"sentiment":"...","emotion":"...","confidence":0.9,"reason":"..."}]

TEKS:
[0] (twitter/Mobil_Listrik) "Pakai BYD M6 buat mudik enak banget, kabin senyap dan biaya ngecas di SPKLU jauh lebih irit dibanding bensin!"
[1] (threads/Elektrifikasi_Kendaraan) "Kesel banget mau ngecas di SPKLU rest area antre 3 jam mana satu mesinnya rusak pula."
[2] (news/Motor_Listrik) "Kementerian Perindustrian mencatat penyaluran kuota subsidi motor listrik mencapai 60 ribu unit sepanjang tahun ini."
"""

r = client.models.generate_content(
    model='gemini-2.5-flash', contents=prompt,
    config={'temperature': 0.1, 'max_output_tokens': 1024}
)
text = r.text.strip()
if text.startswith('```'):
    text = '\n'.join(text.split('\n')[1:])
    if '```' in text:
        text = text[:text.rfind('```')]
text = text.strip()

print("RAW RESPONSE:")
print(text)

parsed = json.loads(text)
print("\nPARSED:")
for item in parsed:
    print(f"[{item['idx']}] Sentiment: {item['sentiment']}, Emotion: {item['emotion']}, Conf: {item['confidence']}, Reason: {item['reason']}")
