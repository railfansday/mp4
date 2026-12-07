import os
import re
from icrawler.builtin import BingImageCrawler
from gtts import gTTS
from moviepy import (
    ImageClip, AudioFileClip, concatenate_videoclips
)
from PIL import Image, ImageOps

# ---------- KONFIGURASI ----------
BERITA_FILE    = "berita.txt"
OUTPUT_DIR     = "output"
RAW_DIR        = os.path.join(OUTPUT_DIR, "raw")
IMAGES_PER_SEG = 2          # gambar per segmen
VIDEO_SIZE     = (1280, 720)
FPS            = 24
LANG_TTS       = "id"
MAX_CHARS_SEG  = 450        # aman untuk gTTS
# -----------------------------------

os.makedirs(RAW_DIR, exist_ok=True)

STOPWORDS_ID = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan",
    "pada", "adalah", "sebagai", "dalam", "tidak", "akan", "juga", "atau",
    "oleh", "karena", "namun", "tetapi", "bahwa", "seperti", "hingga",
    "secara", "lebih", "sangat", "bisa", "dapat", "telah", "sudah", "mereka",
    "kita", "kami", "nya", "pun", "agar", "saat", "ketika", "antara",
}


def clean_markdown(text: str) -> str:
    """Bersihkan simbol Markdown agar tidak ikut dibaca oleh gTTS."""
    text = re.sub(r"^#{1,6}\s*", "", text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"`(.*?)`", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def auto_query(text: str) -> str:
    """Ambil 4-6 kata kunci penting dari teks sebagai query gambar."""
    words = re.findall(r"[A-Za-z0-9À-ÿ]+", text)
    keywords = [w for w in words if w.lower() not in STOPWORDS_ID and len(w) > 2]
    selected = keywords[:6] if keywords else words[:5]
    return " ".join(selected) if selected else "ilustrasi berita"


def split_text_chunks(text: str, max_chars: int = MAX_CHARS_SEG) -> list[str]:
    """Pecah paragraf panjang per kalimat agar tidak melebihi batas gTTS."""
    if len(text) <= max_chars:
        return [text]

    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks = []
    current = ""

    for sent in sentences:
        if not sent:
            continue
        if len(current) + len(sent) + 1 <= max_chars:
            current = f"{current} {sent}".strip()
        else:
            if current:
                chunks.append(current)
            if len(sent) <= max_chars:
                current = sent
            else:
                for i in range(0, len(sent), max_chars):
                    chunks.append(sent[i:i + max_chars].strip())
                current = ""

    if current:
        chunks.append(current)
    return chunks


# ========== 1. BACA BERITA ==========
def load_segments(path=BERITA_FILE):
    """Baca format 'teks|query' maupun artikel teks/Markdown biasa."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path} tidak ditemukan.")

    segs = []
    with open(path, encoding="utf-8") as f:
        for i, raw_line in enumerate(f, 1):
            line = raw_line.strip()
            if not line or set(line) <= {"-", "=", "_"}:
                continue

            if "|" in line:
                teks, query = [x.strip() for x in line.split("|", 1)]
                teks = clean_markdown(teks)
                if not teks:
                    continue
                if not query:
                    query = auto_query(teks)
                for chunk in split_text_chunks(teks):
                    segs.append((chunk, query))
            else:
                teks = clean_markdown(line)
                if not teks:
                    continue
                for chunk in split_text_chunks(teks):
                    segs.append((chunk, auto_query(chunk)))

    if not segs:
        raise ValueError("Tidak ada segmen valid di berita.txt")
    return segs


# ========== 2. DOWNLOAD GAMBAR ==========
def download_images(query, folder, max_num=IMAGES_PER_SEG):
    os.makedirs(folder, exist_ok=True)
    crawler = BingImageCrawler(
        storage={"root_dir": folder},
        downloader_threads=2,
        feeder_threads=1,
        parser_threads=1,
        log_level=40,
    )
    try:
        crawler.crawl(keyword=query, max_num=max_num)
    except Exception as e:
        print(f"      ⚠️ Crawl gagal: {e}")
    imgs = sorted([
        os.path.join(folder, f) for f in os.listdir(folder)
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
        and not f.endswith("_fit.jpg")
    ])
    return imgs


# ========== 3. FIT GAMBAR ==========
def fit_image(path):
    img = ImageOps.fit(
        Image.open(path).convert("RGB"),
        VIDEO_SIZE,
        method=Image.LANCZOS,
    )
    tmp = path + "_fit.jpg"
    img.save(tmp, "JPEG", quality=90)
    return tmp


# ========== 4. BUILD SATU SEGMEN ==========
def build_segment(teks, query, seg_idx):
    print(f"\n🎬 Segmen {seg_idx}")
    print(f"   📝 Teks : {teks[:70]}...")
    print(f"   🔍 Query: {query}")

    # 1) Gambar
    folder = os.path.join(RAW_DIR, f"seg_{seg_idx}")
    imgs = download_images(query, folder)
    if not imgs:
        print("      ⚠️ Tidak ada gambar, pakai placeholder.")
        ph = os.path.join(RAW_DIR, f"ph_{seg_idx}.jpg")
        Image.new("RGB", VIDEO_SIZE, (30, 30, 30)).save(ph)
        imgs = [ph]
    print(f"      → {len(imgs)} gambar")

    # 2) TTS
    audio_path = os.path.join(RAW_DIR, f"a_{seg_idx}.mp3")
    gTTS(text=teks, lang=LANG_TTS, slow=False).save(audio_path)
    audio = AudioFileClip(audio_path)

    # 3) Gabung gambar, durasi = audio / n
    per_img = audio.duration / len(imgs)
    img_clips = []
    for p in imgs:
        fit = fit_image(p)
        img_clips.append(ImageClip(fit).with_duration(per_img))

    video = concatenate_videoclips(img_clips, method="compose")
    video = video.with_audio(audio)
    print(f"   ✅ Durasi segmen: {video.duration:.1f}s")
    return video


# ========== 5. MAIN ==========
def main():
    segments = load_segments()
    print(f"📋 Total segmen: {len(segments)}\n")

    clips = []
    for i, (teks, query) in enumerate(segments, start=1):
        try:
            clip = build_segment(teks, query, i)
            clips.append(clip)
        except Exception as e:
            print(f"   ❌ Gagal segmen {i}: {e}")
            import traceback
            traceback.print_exc()

    if not clips:
        print("❌ Tidak ada segmen berhasil.")
        return

    print(f"\n🔗 Menggabungkan {len(clips)} segmen...")
    final = concatenate_videoclips(clips, method="compose")
    total = final.duration
    print(f"   Total durasi video: {total:.1f}s ({total/60:.1f} menit)")

    out_path = os.path.join(OUTPUT_DIR, "berita_final.mp4")
    print(f"\n💾 Menulis video ke {out_path} ...")
    final.write_videofile(
        out_path,
        fps=FPS,
        codec="libx264",
        audio_codec="aac",
        preset="ultrafast",
        threads=2,
    )
    print(f"\n✅ Selesai: {out_path}")


if __name__ == "__main__":
    main()
