import base64
from contextlib import contextmanager
from datetime import datetime, timedelta
import html as html_lib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
import zipfile

try:
    import torch
except ImportError:
    torch = None

try:
    from PIL import Image, ImageFilter
except ImportError:
    Image = None
    ImageFilter = None

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

from tokenizer import CharTokenizer, matn_yuklash

LOYIHA_PAPKA = Path(__file__).parent
DB_YOLI = Path(os.environ.get("NOVA_DB_PATH", str(LOYIHA_PAPKA / "nova_data.db")))
MATN = matn_yuklash(str(LOYIHA_PAPKA / "data.txt"))
TOKENIZER = CharTokenizer(MATN)
QURILMA = "cuda" if (torch is not None and torch.cuda.is_available()) else "cpu"

# Maxfiy buyruq faqat server tomonida saqlanadi (brauzer kodiga chiqarilmaydi)
MAXFIY_ADMIN_BUYRUQ = os.environ.get("NOVA_SECRET_CMD", "admin_nova_boss")
ESKI_PROMO_BUYRUQ = "/NOVASTRIKE"
ADMIN_NIK = "NOVASTRIKE"
ADMIN_TELEFON = "998884268009"

MODELLAR = {
    "nova-free": {
        "id": "nova-free",
        "nomi": "nova free",
        "daraja": 1,
        "pulli": False,
        "tavsif": "Bepul boshlang'ich model — kundalik tez javoblar uchun (kunlik limitli).",
    },
    "nova-st-5.2": {
        "id": "nova-st-5.2",
        "nomi": "nova.st 5.2",
        "daraja": 2,
        "pulli": True,
        "tavsif": "Kuchaytirilgan pulli model — chuqurroq tahlil, mantiq va kodlash uchun.",
    },
    "novastrike-vinova-5.4": {
        "id": "novastrike-vinova-5.4",
        "nomi": "novastrike.vinova 5.4",
        "daraja": 3,
        "pulli": True,
        "tavsif": "Eng oxirgi flagman model — maksimal aniqlik, fakt tekshiruvi va yuqori sifat.",
    },
}


@contextmanager
def _db():
    conn = sqlite3.connect(DB_YOLI, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Ma'lumotlar bazasini yaratadi va boshlang'ich sozlamalarni kiritadi."""
    with _db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT UNIQUE NOT NULL,
                username TEXT NOT NULL,
                joined_at TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                is_unlimited INTEGER NOT NULL DEFAULT 0,
                allowed_models TEXT NOT NULL DEFAULT '["nova-free"]',
                daily_text_used INTEGER NOT NULL DEFAULT 0,
                daily_image_used INTEGER NOT NULL DEFAULT 0,
                last_reset_date TEXT NOT NULL,
                is_banned INTEGER NOT NULL DEFAULT 0,
                last_ip TEXT NOT NULL DEFAULT '',
                vip_expires_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        for alter_sql in (
            "ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN last_ip TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN vip_expires_at TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN custom_instructions TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN referral_code TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN referred_by INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN bonus_text INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN bonus_image INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN streak_days INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE users ADD COLUMN last_streak_date TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN total_invites INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN warnings_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN google_sub TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN avatar_url TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(alter_sql)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                is_pinned INTEGER NOT NULL DEFAULT 0,
                folder TEXT NOT NULL DEFAULT 'umumiy',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        for alter_c in (
            "ALTER TABLE conversations ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE conversations ADD COLUMN folder TEXT NOT NULL DEFAULT 'umumiy'",
        ):
            try:
                conn.execute(alter_c)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conv_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                has_image INTEGER NOT NULL DEFAULT 0,
                model_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS generated_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                prompt TEXT NOT NULL,
                translated_prompt TEXT NOT NULL,
                model_id TEXT NOT NULL,
                aspect_ratio TEXT NOT NULL DEFAULT '1:1',
                style TEXT NOT NULL DEFAULT 'auto',
                resolution TEXT NOT NULL DEFAULT 'standard',
                is_public INTEGER NOT NULL DEFAULT 0,
                likes_count INTEGER NOT NULL DEFAULT 0,
                image_url TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        for alter_g in (
            "ALTER TABLE generated_images ADD COLUMN resolution TEXT NOT NULL DEFAULT 'standard'",
            "ALTER TABLE generated_images ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE generated_images ADD COLUMN likes_count INTEGER NOT NULL DEFAULT 0",
        ):
            try:
                conn.execute(alter_g)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS image_likes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                image_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(image_id, user_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS promo_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                vip_days INTEGER NOT NULL DEFAULT 7,
                vip_hours INTEGER NOT NULL DEFAULT 0,
                grant_unlimited INTEGER NOT NULL DEFAULT 0,
                allowed_models TEXT NOT NULL DEFAULT '["nova-free"]',
                bonus_text INTEGER NOT NULL DEFAULT 0,
                bonus_image INTEGER NOT NULL DEFAULT 0,
                max_uses INTEGER NOT NULL DEFAULT 1,
                used_count INTEGER NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1,
                is_approved INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        for alter_p in (
            "ALTER TABLE promo_codes ADD COLUMN vip_hours INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE promo_codes ADD COLUMN is_approved INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE promo_codes ADD COLUMN expires_at TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(alter_p)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS promo_redemptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                promo_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                redeemed_at TEXT NOT NULL,
                UNIQUE(promo_id, user_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        boshlangich = {
            "api_provider": "none",
            "api_key": "",
            "hf_token": "",
            "google_client_id": "",
            "free_text_limit": "10",
            "free_image_limit": "2",
            "public_url": "",
            "site_banner": "",
            "banned_words": "",
        }
        for k, v in boshlangich.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v)
            )
        env_gcid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
        cur_gcid = conn.execute("SELECT value FROM settings WHERE key = 'google_client_id'").fetchone()
        if env_gcid and (not cur_gcid or not cur_gcid["value"]):
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('google_client_id', ?)", (env_gcid,))
        env_hf = os.environ.get("HF_TOKEN", "").strip()
        cur_hf = conn.execute("SELECT value FROM settings WHERE key = 'hf_token'").fetchone()
        if env_hf and (not cur_hf or not cur_hf["value"]):
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('hf_token', ?)", (env_hf,))

        # Mavjud foydalanuvchilarga referal kod va streak sanasini biriktiramiz
        missing_refs = conn.execute(
            "SELECT id FROM users WHERE referral_code IS NULL OR referral_code = ''"
        ).fetchall()
        for row in missing_refs:
            ref = f"NV{secrets.token_hex(3).upper()}"
            conn.execute("UPDATE users SET referral_code = ? WHERE id = ?", (ref, row["id"]))
        conn.execute(
            "UPDATE users SET last_streak_date = ? WHERE last_streak_date IS NULL OR last_streak_date = ''",
            (bugungi_sana(),),
        )
        # Agar bulut serverda (Render/Cloud Run) muhit o'zgaruvchisi orqali API kaliti berilgan bo'lsa ulaymiz
        env_gemini = os.environ.get("GEMINI_API_KEY", "").strip()
        env_openai = os.environ.get("OPENAI_API_KEY", "").strip()
        cur_key = conn.execute("SELECT value FROM settings WHERE key = 'api_key'").fetchone()
        if not cur_key or not cur_key["value"]:
            if env_gemini:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('api_provider', 'gemini')")
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('api_key', ?)", (env_gemini,))
            elif env_openai:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('api_provider', 'openai')")
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('api_key', ?)", (env_openai,))
        conn.commit()


def get_settings(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def bugungi_sana() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def hozirgi_vaqt() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


_STREAK_TOASTS: dict[int, str] = {}


def refresh_daily_limits(conn: sqlite3.Connection, user: sqlite3.Row) -> sqlite3.Row:
    """Kunlik hisoblagichni, VIP muddatini va kunlik qaytish (Streak) bonusini yangilaydi."""
    bugun = bugungi_sana()
    changed = False
    if user["last_reset_date"] != bugun:
        conn.execute(
            """
            UPDATE users
            SET daily_text_used = 0, daily_image_used = 0, last_reset_date = ?
            WHERE id = ?
            """,
            (bugun, user["id"]),
        )
        changed = True

    vip_exp = (user["vip_expires_at"] or "").strip()
    if vip_exp and not user["is_admin"]:
        try:
            exp_dt = datetime.strptime(vip_exp, "%Y-%m-%d %H:%M")
            if datetime.now() >= exp_dt:
                conn.execute(
                    """
                    UPDATE users
                    SET is_unlimited = 0, allowed_models = '["nova-free"]', vip_expires_at = ''
                    WHERE id = ?
                    """,
                    (user["id"],),
                )
                changed = True
        except ValueError:
            pass

    last_streak = (user["last_streak_date"] or "").strip()
    if not last_streak:
        conn.execute("UPDATE users SET streak_days = 1, last_streak_date = ? WHERE id = ?", (bugun, user["id"]))
        changed = True
    elif last_streak != bugun and not user["is_banned"]:
        kecha = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        new_streak = (int(user["streak_days"] or 1) + 1) if last_streak == kecha else 1
        conn.execute(
            """
            UPDATE users
            SET streak_days = ?, last_streak_date = ?, bonus_text = bonus_text + 2, bonus_image = bonus_image + 1
            WHERE id = ?
            """,
            (new_streak, bugun, user["id"]),
        )
        msg = f"🔥 {new_streak}-kunlik kirish bonusi: +2 matn va +1 rasm!"
        if new_streak % 7 == 0 and not user["is_admin"]:
            cur_models = set(json.loads(user["allowed_models"] or '["nova-free"]'))
            cur_models.update(["nova-free", "nova-st-5.2"])
            next_day = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
            conn.execute(
                "UPDATE users SET is_unlimited = 1, allowed_models = ?, vip_expires_at = ? WHERE id = ?",
                (json.dumps([m for m in MODELLAR if m in cur_models]), next_day, user["id"]),
            )
            msg = f"🏆 {new_streak} kun ketma-ket! 1 kunlik BEPUL VIP va +2 matn/+1 rasm berildi!"
        _STREAK_TOASTS[int(user["id"])] = msg
        changed = True

    if changed:
        conn.commit()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
    return user


def compute_user_badges(conn: sqlite3.Connection, user: sqlite3.Row) -> list[dict[str, str]]:
    """Foydalanuvchi faolligiga ko'ra yutuq nishonlarini hisoblaydi."""
    uid = user["id"]
    q_cnt = conn.execute(
        "SELECT COUNT(*) FROM messages m JOIN conversations c ON c.id = m.conv_id WHERE c.user_id = ? AND m.role = 'user'",
        (uid,),
    ).fetchone()[0]
    img_cnt = conn.execute("SELECT COUNT(*) FROM generated_images WHERE user_id = ?", (uid,)).fetchone()[0]
    streak = int(user["streak_days"] or 1)
    invites = int(user["total_invites"] or 0)
    badges: list[dict[str, str]] = []
    if q_cnt >= 1:
        badges.append({"icon": "🌱", "label": "Ilk qadam"})
    if q_cnt >= 10:
        badges.append({"icon": "💻", "label": "Suhbat ustasi"})
    if img_cnt >= 5:
        badges.append({"icon": "🎨", "label": "Rassom"})
    if invites >= 1:
        badges.append({"icon": "🤝", "label": "Taklifchi"})
    if streak >= 7:
        badges.append({"icon": "🔥", "label": f"Streak {streak}k"})
    return badges


def check_forbidden_words(conn: sqlite3.Connection, user: sqlite3.Row, text: str, settings: dict[str, str]) -> tuple[bool, int, str]:
    """Taqiqlangan so'zlarni tekshiradi; 2-ogohlantirishda avto-BAN qiladi."""
    if user["is_admin"]:
        return False, 200, ""
    raw_words = (settings.get("banned_words") or "").strip()
    if not raw_words:
        return False, 200, ""
    words = [w.strip().lower() for w in raw_words.split(",") if w.strip()]
    low_txt = text.lower()
    hit = next((w for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low_txt)), None)
    if not hit:
        return False, 200, ""
    new_warn = int(user["warnings_count"] or 0) + 1
    if new_warn >= 2:
        conn.execute("UPDATE users SET warnings_count = ?, is_banned = 1 WHERE id = ?", (new_warn, user["id"]))
        conn.commit()
        return True, 403, f"Taqiqlangan so'z ('{hit}') qayta ishlatilgani uchun siz avtomatik BAN qilindingiz!"
    conn.execute("UPDATE users SET warnings_count = ? WHERE id = ?", (new_warn, user["id"]))
    conn.commit()
    return True, 400, f"⚠️ Ogohlantirish ({new_warn}/2): Taqiqlangan so'z ishlatildi. Qaytarilsa avtomatik BAN beriladi!"


def user_by_token(conn: sqlite3.Connection, token: str | None, client_ip: str = "") -> sqlite3.Row | None:
    if not token:
        if client_ip and client_ip not in ("127.0.0.1", "::1"):
            row = conn.execute("SELECT * FROM users WHERE last_ip = ? ORDER BY id DESC LIMIT 1", (client_ip,)).fetchone()
            if row:
                return refresh_daily_limits(conn, row)
        return None
    row = conn.execute("SELECT * FROM users WHERE token = ?", (token,)).fetchone()
    if row is None:
        if client_ip and client_ip not in ("127.0.0.1", "::1"):
            row = conn.execute("SELECT * FROM users WHERE last_ip = ? ORDER BY id DESC LIMIT 1", (client_ip,)).fetchone()
            if row:
                return refresh_daily_limits(conn, row)
        return None
    return refresh_daily_limits(conn, row)


def generate_ref_code(conn: sqlite3.Connection) -> str:
    """Takrorlanmas referal kod yaratadi."""
    for _ in range(10):
        code = f"NV{secrets.token_hex(3).upper()}"
        exists = conn.execute("SELECT 1 FROM users WHERE referral_code = ?", (code,)).fetchone()
        if not exists:
            return code
    return f"NV{secrets.token_hex(4).upper()}"


def redeem_promo_for_user(conn: sqlite3.Connection, user: sqlite3.Row, raw_code: str) -> tuple[bool, str]:
    """Promokodni (tasdiqlangan va muddati o'tmaganini) tekshirib, foydalanuvchiga VIP yoki bonus beradi."""
    code = (raw_code or "").strip().upper()
    if not code:
        return False, "Promokodni kiriting."
    promo = conn.execute("SELECT * FROM promo_codes WHERE code = ?", (code,)).fetchone()
    if promo is None:
        return False, "Bunday promokod topilmadi."
    if not promo["is_approved"]:
        return False, "Bu promokod hali Admin tomonidan tasdiqlanmagan."
    if not promo["is_active"]:
        return False, "Bu promokod hozircha o'chirilgan."
    exp_str = (promo["expires_at"] or "").strip()
    if exp_str:
        try:
            exp_dt = datetime.strptime(exp_str, "%Y-%m-%d %H:%M")
            if datetime.now() >= exp_dt:
                return False, f"Bu promokodning amal qilish vaqti tugagan ({exp_str})."
        except ValueError:
            pass
    if promo["used_count"] >= promo["max_uses"]:
        return False, "Bu promokoddan foydalanish limiti tugagan."
    already = conn.execute(
        "SELECT 1 FROM promo_redemptions WHERE promo_id = ? AND user_id = ?",
        (promo["id"], user["id"]),
    ).fetchone()
    if already is not None:
        return False, "Siz bu promokoddan allaqachon foydalangansiz."

    cur_models = set(json.loads(user["allowed_models"] or '["nova-free"]'))
    promo_models = json.loads(promo["allowed_models"] or '["nova-free"]')
    cur_models.update(promo_models)
    cur_models.add("nova-free")
    ordered_models = [m for m in MODELLAR.keys() if m in cur_models]

    v_days = int(promo["vip_days"] or 0)
    v_hours = int(promo["vip_hours"] or 0) if "vip_hours" in promo.keys() else 0
    is_unlimited = 1 if (user["is_unlimited"] or promo["grant_unlimited"] or v_days > 0 or v_hours > 0) else 0
    vip_expires_at = user["vip_expires_at"] or ""
    if v_days > 0 or v_hours > 0:
        vip_expires_at = (datetime.now() + timedelta(days=v_days, hours=v_hours)).strftime("%Y-%m-%d %H:%M")

    new_b_text = int(user["bonus_text"] or 0) + int(promo["bonus_text"] or 0)
    new_b_img = int(user["bonus_image"] or 0) + int(promo["bonus_image"] or 0)

    conn.execute(
        """
        UPDATE users
        SET is_unlimited = ?, allowed_models = ?, vip_expires_at = ?, bonus_text = ?, bonus_image = ?
        WHERE id = ?
        """,
        (is_unlimited, json.dumps(ordered_models), vip_expires_at, new_b_text, new_b_img, user["id"]),
    )
    conn.execute("UPDATE promo_codes SET used_count = used_count + 1 WHERE id = ?", (promo["id"],))
    conn.execute(
        "INSERT INTO promo_redemptions (promo_id, user_id, redeemed_at) VALUES (?, ?, ?)",
        (promo["id"], user["id"], hozirgi_vaqt()),
    )
    conn.commit()
    return True, f"Promokod ({code}) muvaffaqiyatli faollashtirildi!"


def kayfiyat_yoriqnomasi(
    mood: str, model_id: str, ai_role: str = "general", custom_instructions: str = ""
) -> str:
    """Model darajasi, AI roli, shaxsiy yo'riqnoma va kayfiyatga mos tizim yo'riqnomasini tuzadi."""
    kayfiyat_matnlari = {
        "auto": "Foydalanuvchining yozuv uslubi va kayfiyatini (xursand, xafa, jiddiy, asabiy, hazilkash) aniqla va shunga mos ohangda javob ber. Agar u o'zi qanday ohangda gaplashishni so'rasa, aynan shunday gaplash.",
        "friendly": "Do'stona, samimiy va iliq kayfiyatda suhbatlash.",
        "serious": "Jiddiy, rasmiy, vazmin va professional ohangda javob ber.",
        "empathetic": "Mehribon, tushunadigan va dalda beruvchi ohangda gaplash.",
        "concise": "Juda qisqa, lo'nda va aniq faktlar bilan javob ber.",
    }
    rol_matnlari = {
        "general": "Sen universal aqlli yordamchisan. Har qanday mavzuda tushunarli yordam ber.",
        "coder": "Sen tajribali dasturchi ustozsan. Toza, xatosiz kod yoz, xatolarni aniq ko'rsat va qisqacha tushuntir.",
        "tutor": "Sen ingliz va o'zbek tillari bo'yicha repetitorsan. Tarjima, grammatika va talaffuzni misollar bilan tushuntir.",
        "creator": "Sen Telegram va Instagram kontent mutaxassisisan. Qiziqarli postlar, ssenariylar va kreativ g'oyalar ber.",
        "math": "Sen matematika va maktab fanlari ustozisan. Masalalarni qadam-baqadam, tushunarli qilib yechib ber.",
    }
    model_kuchi = {
        "nova-free": "Sen nova free (boshlang'ich) modelisan. Qisqa va tushunarli yordam ber.",
        "nova-st-5.2": "Sen nova.st 5.2 modelisan. Chuqur tahlil, mantiqiy asoslash va aniq misollar bilan javob ber.",
        "novastrike-vinova-5.4": "Sen novastrike.vinova 5.4 — eng kuchli flagman modelisan. Har bir faktni tekshir, mantiqiy xatoga yo'l qo'yma, eng yuqori aniqlik va eng ravon o'zbek tilida javob ber.",
    }
    custom_block = ""
    ci = (custom_instructions or "").strip()[:800]
    if ci:
        custom_block = f"\nFOYDALANUVCHINING DOIMIY SHAXSIY YO'RIQNOMASI: {ci}"
    return (
        f"{model_kuchi.get(model_id, '')}\n"
        f"ROL: {rol_matnlari.get(ai_role, rol_matnlari['general'])}\n"
        "MUHIM QOIDA: Hech qachon taxminiy yoki uydirma ma'lumot aytma. Faqat aniq, tekshirilgan faktlarga tayan. "
        "Agar biror narsaga 100% ishonching komil bo'lmasa, buni ochiq tan ol.\n"
        f"KAYFIYAT VA USLUB: {kayfiyat_matnlari.get(mood, kayfiyat_matnlari['auto'])}"
        f"{custom_block}"
    )


def _is_public_hostname(hostname: str) -> bool:
    """Mahalliy tarmoq va SSRF hujumlarining oldini olish uchun hostni tekshiradi."""
    if not hostname or hostname.lower() in ("localhost", "ip6-localhost"):
        return False
    try:
        infos = socket.getaddrinfo(hostname, None)
        for info in infos:
            ip_str = info[4][0].split("%")[0]
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
                or ip_obj.is_unspecified
            ):
                return False
        return bool(infos)
    except Exception:
        return False


def fetch_url_readable_text(url: str) -> str:
    """Ochiq HTTP/HTTPS sahifadan matnni xavfsiz yuklab olib tozalaydi."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    if not _is_public_hostname(parsed.hostname):
        return ""
    req = urllib.request.Request(
        url.strip(),
        headers={"User-Agent": "Mozilla/5.0 (compatible; NovaStrikeAI/2.0)"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        ctype = resp.headers.get("Content-Type", "")
        if "text" not in ctype.lower() and "html" not in ctype.lower() and "json" not in ctype.lower():
            return ""
        raw = resp.read(400_000).decode("utf-8", errors="ignore")
    cleaned = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:10000]


def inject_url_context(prompt: str) -> tuple[str, list[str]]:
    """Matn ichida ochiq veb silka bo'lsa, sahifa mazmunini kontekstga qo'shadi."""
    urls = re.findall(r"https?://[^\s<>'\"`)\]]+", prompt)
    if not urls:
        return prompt, []
    fetched: list[str] = []
    used_urls: list[str] = []
    for u in urls[:2]:
        try:
            body = fetch_url_readable_text(u)
            if body and len(body) > 40:
                fetched.append(f"[Veb-sahifa mazmuni ({u})]:\n{body}")
                used_urls.append(u)
        except Exception:
            continue
    if not fetched:
        return prompt, []
    ctx = "\n\n".join(fetched)
    return f"{ctx}\n\nFoydalanuvchi savoli: {prompt}", used_urls


def extract_document_text(kind: str, raw_b64: str, filename: str) -> str:
    """PDF va DOCX fayllardan matnni ajratib oladi."""
    try:
        raw_bytes = base64.b64decode(raw_b64)
    except Exception:
        return ""
    if len(raw_bytes) > 8_000_000:
        raise ValueError("Hujjat hajmi juda katta (maksimal 6 MB).")

    if kind == "docx":
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_data = zf.read("word/document.xml")
        root = ET.fromstring(xml_data)
        paras: list[str] = []
        for p in root.iter():
            if p.tag.endswith("}p"):
                texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                if texts:
                    paras.append("".join(texts))
        return "\n".join(paras).strip()[:20000]

    if kind == "pdf":
        if PdfReader is None:
            return ""
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages_text: list[str] = []
        for i, page in enumerate(reader.pages[:25]):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_text.append(f"[Sahifa {i + 1}]\n{txt}")
        return "\n\n".join(pages_text).strip()[:20000]

    return ""


def detect_provider_from_key(api_key: str) -> str | None:
    """API kalit prefiksiga qarab provayderni avtomatik aniqlaydi."""
    k = api_key.strip()
    if k.startswith(("AIza", "AQ.")):
        return "gemini"
    if k.startswith("sk-"):
        return "openai"
    return None


def call_gemini_text(
    api_key: str,
    model_id: str,
    prompt: str,
    system_prompt: str,
    history: list[dict] | None = None,
    image_att: dict | None = None,
) -> str:
    """Google Gemini API orqali ko'p qadamli kontekst va Vision bilan javob oladi."""
    if model_id == "novastrike-vinova-5.4":
        candidates = [
            ("gemini-3.8-flash", True),
            ("gemini-3.6-flash", True),
            ("gemini-3.6-flash", False),
            ("gemini-3.5-flash", False),
            ("gemini-3.5-flash-lite", False),
            ("gemini-flash-lite-latest", False),
        ]
    elif model_id == "nova-st-5.2":
        candidates = [
            ("gemini-3.6-flash", False),
            ("gemini-3.5-flash", False),
            ("gemini-3.8-flash", False),
            ("gemini-3.5-flash-lite", False),
            ("gemini-flash-lite-latest", False),
        ]
    else:
        candidates = [
            ("gemini-3.5-flash-lite", False),
            ("gemini-flash-lite-latest", False),
            ("gemini-3.5-flash", False),
            ("gemini-3.6-flash", False),
        ]

    contents: list[dict] = []
    if history:
        for h in history:
            role = "model" if h.get("role") == "model" else "user"
            txt = (h.get("content") or "").strip()
            if txt:
                contents.append({"role": role, "parts": [{"text": txt}]})

    user_parts: list[dict] = [{"text": prompt}]
    if image_att and image_att.get("data"):
        user_parts.append(
            {
                "inlineData": {
                    "mimeType": image_att.get("mime_type", "image/jpeg"),
                    "data": image_att["data"],
                }
            }
        )
    contents.append({"role": "user", "parts": user_parts})

    last_err: Exception | None = None
    for gemini_model, use_search in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent?key={api_key}"
        payload: dict = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.35 if model_id == "novastrike-vinova-5.4" else (0.55 if model_id == "nova-st-5.2" else 0.75),
            },
        }
        if use_search:
            payload["tools"] = [{"google_search": {}}]

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=22) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data["candidates"][0]["content"]["parts"]
            text = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
            if text:
                return text
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in (400, 404, 429, 503):
                continue
            raise
        except (urllib.error.URLError, TimeoutError, socket.timeout) as err:
            last_err = err
            continue
    if last_err is not None:
        raise last_err
    raise RuntimeError("Gemini modelidan javob olinmadi.")


def call_openai_text(
    api_key: str,
    model_id: str,
    prompt: str,
    system_prompt: str,
    history: list[dict] | None = None,
    image_att: dict | None = None,
) -> str:
    """OpenAI API orqali kontekst va Vision bilan matnli javob oladi."""
    if model_id == "novastrike-vinova-5.4":
        oa_model = "gpt-4.1"
    elif model_id == "nova-st-5.2":
        oa_model = "gpt-4o"
    else:
        oa_model = "gpt-4o-mini"

    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    if history:
        for h in history:
            role = "assistant" if h.get("role") == "model" else "user"
            txt = (h.get("content") or "").strip()
            if txt:
                messages.append({"role": role, "content": txt})

    if image_att and image_att.get("data"):
        mime = image_att.get("mime_type", "image/jpeg")
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_att['data']}"}},
                ],
            }
        )
    else:
        messages.append({"role": "user", "content": prompt})

    payload = {
        "model": oa_model,
        "messages": messages,
        "temperature": 0.4 if model_id == "novastrike-vinova-5.4" else 0.7,
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


UZBEK_VISUAL_DICT = [
    ("yasab ber", ""),
    ("chizib ber", ""),
    ("yaratib ber", ""),
    ("qilib ber", ""),
    ("rasmini", ""),
    ("rasmlar", ""),
    ("rasmi", ""),
    ("rasm", ""),
    ("surati", ""),
    ("surat", ""),
    ("chizib", ""),
    ("yasab", ""),
    ("yaratib", ""),
    ("chiz", ""),
    ("yarat", ""),
    ("yasa", ""),
    ("ko'rsat", ""),
    ("iltimos", ""),
    ("menga", ""),
    ("bitta", ""),
    ("kerak", ""),
    ("avtomobil", "sports car automobile"),
    ("mashina", "modern car automobile"),
    ("moshina", "modern car automobile"),
    ("mototsikl", "motorcycle"),
    ("velosiped", "bicycle"),
    ("samolyot", "airplane"),
    ("vertolyot", "helicopter"),
    ("kema", "ship"),
    ("mushuk", "cat"),
    ("kuchuk", "dog"),
    ("it", "dog"),
    ("ot", "horse"),
    ("sher", "lion"),
    ("yo'lbars", "tiger"),
    ("bo'ri", "wolf"),
    ("ayiq", "bear"),
    ("burgut", "eagle"),
    ("qush", "bird"),
    ("baliq", "fish"),
    ("atirgul", "red rose flower"),
    ("gul", "flower"),
    ("daraxt", "tree"),
    ("o'rmon", "forest"),
    ("tog'", "mountain"),
    ("tog", "mountain"),
    ("daryo", "river"),
    ("dengiz", "ocean"),
    ("ko'l", "lake"),
    ("quyosh", "sun sunset"),
    ("oy", "moon"),
    ("yulduz", "stars"),
    ("osmon", "sky"),
    ("bulut", "clouds"),
    ("qor", "snow"),
    ("yomg'ir", "rain"),
    ("shahar", "cityscape"),
    ("qishloq", "village"),
    ("saroy", "palace"),
    ("qasr", "castle"),
    ("uy", "modern house"),
    ("xona", "room interior"),
    ("robot", "futuristic robot"),
    ("kosmos", "outer space galaxy"),
    ("sayyora", "planet"),
    ("kompyuter", "computer"),
    ("telefon", "smartphone"),
    ("kitob", "book"),
    ("olma", "red apple"),
    ("choy", "tea cup"),
    ("non", "bread"),
    ("qizil", "red"),
    ("qora", "black"),
    ("oq", "white"),
    ("ko'k", "blue"),
    ("yashil", "green"),
    ("sariq", "yellow"),
    ("oltin", "golden"),
    ("kumush", "silver"),
    ("chiroyli", "beautiful"),
    ("zamonaviy", "modern futuristic"),
    ("sport", "sports"),
    ("tez", "fast"),
    ("katta", "large"),
    ("kichik", "cute small"),
    ("yangi", "brand new"),
    ("eski", "vintage classic"),
    ("tungi", "nighttime"),
    ("kecha", "night"),
    ("toshkent", "Tashkent city"),
    ("samarqand", "Samarkand Registan"),
    ("buxoro", "Bukhara"),
    ("xiva", "Khiva Ichan Kala"),
    ("o'zbek", "Uzbek traditional"),
    ("do'ppi", "Uzbek embroidered skullcap"),
    ("bayroq", "Uzbekistan flag"),
    ("qilich", "glowing katana sword"),
    ("qalqon", "armored shield"),
    ("jangchi", "armored warrior"),
    ("samuray", "samurai warrior"),
    ("ninja", "shadow ninja"),
    ("qahramon", "hero character"),
    ("sehrgar", "arcane wizard mage"),
    ("malika", "princess in royal gown"),
    ("shoh", "king on throne"),
    ("ajdarho", "fierce majestic dragon"),
    ("ajdar", "majestic dragon"),
    ("tulki", "fox"),
    ("ilvirs", "snow leopard"),
    ("lochin", "falcon"),
    ("ilon", "serpent dragon snake"),
    ("kapalak", "vibrant butterfly"),
    ("raketa", "space rocket"),
    ("poezd", "high speed train"),
    ("kosmonavt", "astronaut in spacesuit"),
    ("kiberpank", "cyberpunk neon sci-fi"),
    ("anime", "2D anime style"),
    ("sharshara", "waterfall"),
    ("cho'l", "golden desert dunes"),
    ("qish", "winter snow"),
    ("yoz", "sunny summer"),
    ("kuz", "golden autumn leaves"),
    ("bahor", "spring cherry blossoms"),
    ("tong", "golden sunrise"),
    ("ko'cha", "busy street"),
    ("bino", "modern architecture building"),
    ("masjid", "ornate turquoise dome mosque"),
    ("suv", "crystal clear water"),
    ("olov", "blazing flames"),
    ("chaqmoq", "electric lightning"),
    ("muz", "crystalline ice"),
    ("kamalak", "rainbow"),
    ("pushti", "pink"),
    ("binafsha", "purple neon violet"),
    ("kofe", "steaming coffee cup"),
    ("gitara", "electric guitar"),
    ("naushnik", "headphones"),
    ("ko'zoynak", "stylish sunglasses"),
    ("soyabon", "umbrella in rain"),
    ("soat", "luxury wristwatch"),
    ("qiz", "young woman portrait"),
    ("ayol", "woman"),
    ("erkak", "man"),
    ("bola", "boy"),
    ("odam", "person"),
    ("chapda", "on the left side"),
    ("o'ngda", "on the right side"),
    ("tepada", "above at the top"),
    ("pastda", "below at the bottom"),
    ("orqasida", "in the background behind"),
    ("oldida", "in the foreground in front"),
    ("yonida", "next to beside"),
    ("ustida", "standing on top of"),
    ("ichida", "inside"),
    ("qo'lida", "holding in hand"),
    ("boshida", "wearing on head"),
    ("kiyingan", "dressed wearing"),
    ("ko'ylak", "stylish shirt dress outfit"),
    ("shim", "pants trousers"),
    ("kurtka", "jacket coat"),
    ("toj", "royal golden crown"),
    ("qanot", "majestic detailed wings"),
    ("deraza", "window"),
    ("eshik", "door"),
    ("stol", "wooden table"),
    ("stul", "chair"),
    ("chiroq", "glowing lamp light"),
    ("yuz", "detailed face expression"),
    ("ko'z", "expressive eyes"),
    ("soch", "detailed hair"),
    ("kiyim", "detailed outfit clothing"),
    ("yorug'lik", "cinematic lighting"),
    ("soya", "dramatic shadows"),
    ("gul", "blooming flower"),
    ("taxt", "ornate throne"),
    ("zireh", "intricate armor"),
    ("qor", "falling snow"),
    ("yomg'ir", "rain drops"),
    ("tabiat", "scenic nature landscape"),
]


def free_uz_to_en(text: str) -> str:
    """Kalitsiz rejimda o'zbekcha rasm tavsifini grammatik jihatdan inglizchaga tarjima qiladi."""
    clean = (text or "").strip()
    if not clean or clean.isascii():
        return clean
    try:
        q = urllib.parse.quote(clean, safe="")
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=uz&tl=en&dt=t&q={q}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parts = [seg[0] for seg in (data[0] or []) if isinstance(seg, list) and seg and seg[0]]
        translated = " ".join(parts).strip()
        if translated and translated.lower() != clean.lower():
            return translated
    except Exception:
        pass
    return ""


def uzbek_to_english_visual(prompt: str) -> str:
    """O'zbekcha rasm tavsifini ishonchli lug'at asosida inglizcha vizual kalit so'zlarga o'giradi."""
    text = (
        prompt.strip()
        .replace("’", "'")
        .replace("‘", "'")
        .replace("`", "'")
        .replace("ʻ", "'")
        .lower()
    )
    for uz_phrase in ("yasab ber", "chizib ber", "yaratib ber", "qilib ber"):
        text = text.replace(uz_phrase, " ")

    tokens = re.findall(r"[a-z0-9']+|[а-яё0-9]+", text)
    exact_map = {uz_word: en_word for uz_word, en_word in UZBEK_VISUAL_DICT}
    prefix_items = sorted((item for item in UZBEK_VISUAL_DICT if len(item[0]) >= 4), key=lambda kv: len(kv[0]), reverse=True)
    mapped: list[str] = []
    for tok in tokens:
        matched = exact_map.get(tok)
        if matched is None:
            for uz_word, en_word in prefix_items:
                if tok.startswith(uz_word):
                    matched = en_word
                    break
        if matched is not None:
            if matched:
                mapped.append(matched)
        else:
            mapped.append(tok)
    result = " ".join(mapped).strip()
    return result or prompt.strip()


IMAGE_STYLE_MAP = {
    "auto": "",
    "realistic": "photorealistic 8k DSLR photography, natural lighting, authentic textures, sharp focus",
    "anime": "2D anime film screencap, sharp black ink outlines, vibrant cel shading, rich anime colors, dramatic lighting, detailed anime background",
    "3d": "3D Unreal Engine 5 render, volumetric lighting, smooth detailed materials, sharp focus",
    "cyberpunk": "futuristic cyberpunk neon cityscape aesthetic, moody reflections, sci-fi details, sharp focus",
    "logo": "clean minimalist flat vector logo emblem, sharp geometric shapes, centered on solid clean background",
}

ANIME_NEGATIVE_PROMPT = (
    "lowres, blurry, ugly, deformed, bad anatomy, bad hands, extra fingers, missing limbs, out of frame, "
    "cut off, cropped, partial subject, 3d render, cgi, photorealistic, realistic photo, doll skin, waxy skin, watermark, text, signature"
)
GENERAL_NEGATIVE_PROMPT = (
    "lowres, blurry, distorted, bad anatomy, deformed, ugly, cropped, cut off, out of frame, "
    "missing objects, missing limbs, partial subject, extra fingers, watermark, text, signature"
)


def image_dimensions(
    model_id: str, aspect_ratio: str, max_dim: int = 1024, resolution_mode: str = "standard"
) -> tuple[int, int]:
    """Model darajasi, format va sifat rejimiga mos (64 ga karrali) rasm o'lchamini qaytaradi."""
    if resolution_mode == "1080p" and max_dim >= 1024:
        hd_map = {"1:1": (1024, 1024), "9:16": (768, 1344), "16:9": (1344, 768)}
        return hd_map.get(aspect_ratio, (1024, 1024))
    base_map = {
        "nova-free": {"1:1": (768, 768), "9:16": (576, 1024), "16:9": (1024, 576)},
        "nova-st-5.2": {"1:1": (896, 896), "9:16": (640, 1088), "16:9": (1088, 640)},
        "novastrike-vinova-5.4": {"1:1": (1024, 1024), "9:16": (704, 1216), "16:9": (1216, 704)},
    }
    w, h = base_map.get(model_id, base_map["nova-free"]).get(aspect_ratio, (768, 768))
    if max_dim <= 512:
        if aspect_ratio == "9:16":
            return (384, 512)
        if aspect_ratio == "16:9":
            return (512, 384)
        return (512, 512)
    return (w, h)


def target_1080_size(aspect_ratio: str) -> tuple[int, int]:
    if aspect_ratio == "9:16":
        return (1080, 1920)
    if aspect_ratio == "16:9":
        return (1920, 1080)
    return (1080, 1080)


def finalize_image_quality(
    data_url: str, aspect_ratio: str, style: str, resolution_mode: str = "standard"
) -> tuple[str, int, int]:
    """Pillow yordamida rasmni proporsiyani buzmasdan 1080px Full HD ga chiqaradi va chiziqlarini tiniqlashtiradi."""
    if Image is None or not data_url.startswith("data:") or ";base64," not in data_url:
        w, h = target_1080_size(aspect_ratio) if resolution_mode == "1080p" else (768, 768)
        return data_url, w, h
    try:
        _, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
        im = Image.open(io.BytesIO(raw))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
        if resolution_mode == "1080p":
            tw, th = target_1080_size(aspect_ratio)
            src_ratio = im.width / max(1, im.height)
            tgt_ratio = tw / max(1, th)
            if abs(src_ratio - tgt_ratio) / tgt_ratio <= 0.14:
                if im.size != (tw, th):
                    im = im.resize((tw, th), Image.Resampling.LANCZOS)
            else:
                long_target = max(tw, th)
                scale = long_target / max(1, max(im.width, im.height))
                nw = max(1, int(round(im.width * scale)))
                nh = max(1, int(round(im.height * scale)))
                if (nw, nh) != im.size:
                    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        if ImageFilter is not None and (resolution_mode == "1080p" or style == "anime"):
            pct = 135 if style == "anime" else 115
            im = im.filter(ImageFilter.UnsharpMask(radius=1.1, percent=pct, threshold=2))
        buf = io.BytesIO()
        im.save(buf, format="WEBP", quality=92, method=4)
        out_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/webp;base64,{out_b64}", im.width, im.height
    except Exception:
        w, h = target_1080_size(aspect_ratio) if resolution_mode == "1080p" else (768, 768)
        return data_url, w, h


def enhance_image_prompt(
    prompt: str, model_id: str, provider: str, api_key: str, style: str = "auto"
) -> str:
    """O'zbekcha yoki qisqa rasm tavsifini barcha detallarini saqlagan aniq inglizcha promptga o'giradi."""
    clean = prompt.strip()
    dict_prompt = uzbek_to_english_visual(clean)
    chosen_style = IMAGE_STYLE_MAP.get(style, "")

    completeness_cue = (
        "centered whole emblem clearly visible with clean margin"
        if style == "logo"
        else "complete uncropped scene, all requested subjects and background elements clearly visible, well-framed"
    )
    if style == "anime":
        style_hint = f"{chosen_style}, {completeness_cue}"
    elif chosen_style:
        style_hint = f"{chosen_style}, {completeness_cue}, high detail, sharp focus"
    else:
        style_hint = (
            f"ultra sharp focus, vivid high detail, {completeness_cue}"
            if model_id == "novastrike-vinova-5.4"
            else (f"crisp composition, high detail, {completeness_cue}" if model_id == "nova-st-5.2" else f"clean crisp digital art, {completeness_cue}")
        )

    sys_trans = (
        "You are an exact text-to-image prompt translator. Translate user prompts faithfully into concise English, "
        "preserving EVERY object, character, color, clothing item, pose, spatial layout (left/right/background/foreground), "
        "and count without omitting anything. Put the exact MAIN SUBJECT FIRST. Output ONLY the final prompt."
    )
    user_trans = (
        "Translate this image request literally into a complete, vivid English image prompt. "
        "STRICT COMPLETENESS RULES:\n"
        "1. Put the EXACT main subject FIRST (never replace an animal/object with a human).\n"
        "2. Keep EVERY single detail, secondary object, clothing, color, spatial relation, and background element requested — do NOT skip any part.\n"
        f"3. Append this framing & style AFTER the subject: {style_hint}.\n"
        + ("4. CRITICAL: Keep it bright 2D anime illustration — NEVER write photorealistic, photo, humanize, or 3D.\n" if style == "anime" else "")
        + f"User request: {clean}\nDictionary clue: {dict_prompt}"
    )

    if provider == "gemini" and api_key:
        try:
            translated = call_gemini_text(api_key, "nova-free", user_trans, sys_trans)
            if translated and len(translated) < 1000:
                res_txt = translated.strip().strip('"').strip("'")
                if style == "anime":
                    res_txt = re.sub(r"\b(photorealistic|photo|dslr|3d render)\b", "", res_txt, flags=re.I)
                    res_txt = re.sub(r"\s+,", ",", res_txt).strip()
                return res_txt[:850]
        except Exception:
            pass
    elif provider == "openai" and api_key:
        try:
            translated = call_openai_text(api_key, "nova-free", user_trans, sys_trans)
            if translated and len(translated) < 1000:
                return translated.strip().strip('"').strip("'")[:850]
        except Exception:
            pass

    auto_en = free_uz_to_en(clean)
    base_en = auto_en if auto_en else dict_prompt
    return f"{base_en}, {style_hint}"[:850]


def describe_image_for_stylize(
    provider: str, api_key: str, prompt: str, style: str, ref_image: dict
) -> str:
    """Yuklangan rasm/eskizni tahlil qilib, tanlangan uslubga mos inglizcha rasm promptiga aylantiradi."""
    if not api_key or provider not in ("gemini", "openai"):
        raise RuntimeError("Rasm asosida stilizatsiya qilish uchun Admin paneldan Gemini yoki OpenAI API ulanishi kerak.")
    style_desc = IMAGE_STYLE_MAP.get(style) or "high detail artistic illustration"
    sys_p = (
        "You convert uploaded photos/sketches into accurate image-generation prompts. "
        "Describe the exact subject, gender/animal/object, pose, hair, clothing, colors, expression, and background in rich concrete English. "
        "Put the MAIN SUBJECT FIRST, apply the requested art style cleanly, and output ONLY the English prompt."
    )
    extra = f" Extra user instruction: {prompt}." if prompt else ""
    if style == "anime":
        style_rule = f"Transform the subject cleanly into pure 2D anime style ({style_desc}). NEVER use photorealistic/photo words."
    else:
        style_rule = f"Apply this visual style cleanly: {style_desc}."
    user_p = f"Describe this image accurately so an AI generator recreates the same subject/composition.{extra}\n{style_rule}"
    if provider == "gemini":
        res = call_gemini_text(api_key, "nova-free", user_p, sys_p, image_att=ref_image)
    else:
        res = call_openai_text(api_key, "nova-free", user_p, sys_p, image_att=ref_image)
    res_clean = res.strip().strip('"').strip("'")
    if style == "anime":
        res_clean = re.sub(r"\b(photorealistic|photo|dslr|3d render)\b", "", res_clean, flags=re.I)
    return res_clean[:480]


def translate_text_with_ai(provider: str, api_key: str, text: str, src: str, tgt: str) -> str:
    """Matnni tanlangan tilga AI yordamida sifatli tarjima qiladi."""
    lang_names = {
        "auto": "avtomatik aniqlangan til",
        "uz": "O'zbek tili",
        "en": "Ingliz tili",
        "ru": "Rus tili",
        "tr": "Turk tili",
    }
    tgt_name = lang_names.get(tgt, "O'zbek tili")
    src_name = lang_names.get(src, "avtomatik til")
    if not api_key or provider not in ("gemini", "openai"):
        raise RuntimeError("Tezkor tarjimon ishlashi uchun Admin paneldan Gemini yoki OpenAI API kalitini ulang.")
    sys_p = (
        f"Sen professional tarjimonsan. Matnni {src_name} dan {tgt_name} ga tabiiy, xatosiz va ma'nosini saqlab tarjima qil. "
        "Faqat tarjima matnini qaytar, ortiqcha izoh qo'shma."
    )
    if provider == "gemini":
        return call_gemini_text(api_key, "nova-free", text, sys_p)
    return call_openai_text(api_key, "nova-free", text, sys_p)


def _gradio_extract_image_url(sse_text: str) -> str | None:
    lines = sse_text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("event:") and "complete" in line:
            for j in range(i + 1, len(lines)):
                if lines[j].startswith("data:"):
                    arr = json.loads(lines[j][5:].strip())
                    def _find(obj):
                        if isinstance(obj, dict) and isinstance(obj.get("url"), str):
                            return obj["url"]
                        if isinstance(obj, list):
                            for it in obj:
                                u = _find(it)
                                if u:
                                    return u
                        return None
                    return _find(arr)
    return None


def _download_data_url(url: str, headers: dict[str, str] | None = None, timeout: int = 25) -> str:
    hdrs = {"User-Agent": "Mozilla/5.0"}
    if headers:
        hdrs.update(headers)
    with urllib.request.urlopen(urllib.request.Request(url, headers=hdrs), timeout=timeout) as resp:
        raw = resp.read()
        mime = resp.headers.get("Content-Type", "image/webp").split(";")[0].strip()
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def call_animagine_hf_image(
    prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1", hf_token: str = "", resolution_mode: str = "standard"
) -> str:
    """Anime uslubi uchun maxsus Animagine XL 4.0 dvigateli (HF Space)."""
    w, h = image_dimensions(model_id, aspect_ratio, max_dim=1024, resolution_mode=resolution_mode)
    hdrs = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    if hf_token:
        hdrs["Authorization"] = f"Bearer {hf_token}"
    steps = 26 if model_id == "nova-free" else 28
    payload = {
        "data": [prompt, ANIME_NEGATIVE_PROMPT, 0, w, h, 6.0, steps, "Euler a", f"{w} x {h}", "(None)", False, 0.55, 1.5, True]
    }
    api_url = "https://asahina2k-animagine-xl-4-0.hf.space/call/generate"
    with urllib.request.urlopen(urllib.request.Request(api_url, data=json.dumps(payload).encode("utf-8"), headers=hdrs), timeout=16) as r:
        eid = json.loads(r.read().decode("utf-8"))["event_id"]
    with urllib.request.urlopen(urllib.request.Request(f"{api_url}/{eid}", headers=hdrs), timeout=50) as sr:
        sse = sr.read().decode("utf-8", errors="ignore")
    img_url = _gradio_extract_image_url(sse)
    if not img_url:
        raise RuntimeError(f"Animagine XL xatosi: {sse[:160]}")
    return _download_data_url(img_url, headers={"Authorization": f"Bearer {hf_token}"} if hf_token else None)


def call_zimage_hf_image(
    prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1", hf_token: str = "", resolution_mode: str = "standard"
) -> str:
    """Yuqori aniqlikli Tongyi-MAI Z-Image-Turbo dvigateli (1280px+ / 1536px gacha)."""
    res_map = {
        "1:1": "1280x1280 ( 1:1 )" if resolution_mode == "1080p" else "1024x1024 ( 1:1 )",
        "9:16": "864x1536 ( 9:16 )" if resolution_mode == "1080p" else "720x1280 ( 9:16 )",
        "16:9": "1536x864 ( 16:9 )" if resolution_mode == "1080p" else "1280x720 ( 16:9 )",
    }
    hdrs = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    if hf_token:
        hdrs["Authorization"] = f"Bearer {hf_token}"
    steps = 8 if model_id == "nova-free" else 9
    payload = {"data": [prompt, res_map.get(aspect_ratio, "1024x1024 ( 1:1 )"), 42, steps, 3.0, True, []]}
    api_url = "https://tongyi-mai-z-image-turbo.hf.space/gradio_api/call/generate"
    with urllib.request.urlopen(urllib.request.Request(api_url, data=json.dumps(payload).encode("utf-8"), headers=hdrs), timeout=16) as r:
        eid = json.loads(r.read().decode("utf-8"))["event_id"]
    with urllib.request.urlopen(urllib.request.Request(f"{api_url}/{eid}", headers=hdrs), timeout=45) as sr:
        sse = sr.read().decode("utf-8", errors="ignore")
    img_url = _gradio_extract_image_url(sse)
    if not img_url:
        raise RuntimeError(f"Z-Image-Turbo xatosi: {sse[:160]}")
    return _download_data_url(img_url, headers={"Authorization": f"Bearer {hf_token}"} if hf_token else None)


def call_hf_router_image(
    prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1", hf_token: str = "", resolution_mode: str = "standard"
) -> str:
    """Hugging Face token berilganda to'g'ridan-to'g'ri Inference Router orqali tezkor FLUX rasm oladi."""
    if not hf_token:
        raise RuntimeError("HF token kiritilmagan")
    w, h = image_dimensions(model_id, aspect_ratio, max_dim=1024, resolution_mode=resolution_mode)
    payload = {"inputs": prompt, "parameters": {"width": w, "height": h, "num_inference_steps": 4}}
    req = urllib.request.Request(
        "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {hf_token}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw = resp.read()
        mime = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def call_flux_hf_image(
    prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1", hf_token: str = "", resolution_mode: str = "standard"
) -> str:
    """Hugging Face FLUX.1-schnell Space orqali yuqori sifatli rasm yaratadi."""
    steps_map = {"nova-free": 4, "nova-st-5.2": 4, "novastrike-vinova-5.4": 6}
    w, h = image_dimensions(model_id, aspect_ratio, max_dim=1024, resolution_mode=resolution_mode)
    steps = steps_map.get(model_id, 4)
    api_url = "https://black-forest-labs-flux-1-schnell.hf.space/gradio_api/call/infer"
    hdrs = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    if hf_token:
        hdrs["Authorization"] = f"Bearer {hf_token}"

    payload = {"data": [prompt, 0, True, w, h, steps]}
    with urllib.request.urlopen(urllib.request.Request(api_url, data=json.dumps(payload).encode("utf-8"), headers=hdrs), timeout=20) as resp:
        event_id = json.loads(resp.read().decode("utf-8"))["event_id"]

    with urllib.request.urlopen(urllib.request.Request(f"{api_url}/{event_id}", headers=hdrs), timeout=50) as stream_resp:
        sse_text = stream_resp.read().decode("utf-8", errors="ignore")

    img_file_url = _gradio_extract_image_url(sse_text)
    if not img_file_url:
        raise RuntimeError(f"FLUX javobida rasm topilmadi: {sse_text[:180]}")
    return _download_data_url(img_file_url, headers={"Authorization": f"Bearer {hf_token}"} if hf_token else None)


def call_free_pollinations_image(
    prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1", resolution_mode: str = "standard"
) -> str:
    """Pollinations neyrotarmog'i orqali tez, ishonchli va yuqori sifatli rasm yaratadi."""
    w, h = image_dimensions(model_id, aspect_ratio, max_dim=1024, resolution_mode=resolution_mode)
    encoded = urllib.parse.quote(prompt, safe="")
    last_err: Exception | None = None
    # 1-urinishda turbo/standart model, 2-urinishda flux modeli
    for model_param in ["", "&model=flux"]:
        seed = random.randint(1, 999999)
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width={w}&height={h}&nologo=true&seed={seed}{model_param}"
        )
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "image/*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                raw = resp.read()
                mime = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
            if len(raw) < 2000 or "image" not in mime.lower():
                continue
            return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
        except Exception as err:
            last_err = err
            time.sleep(1)
            continue
    if last_err:
        raise last_err
    raise RuntimeError("Rasm serveri javob bermadi.")


def call_aihorde_image(
    prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1", style: str = "auto"
) -> str:
    """API kalitsiz AI Horde orqali 0-kudos limitida (512px) tez anime/SD modelini ishga tushiradi."""
    if style == "anime":
        chosen_models = ["Counterfeit", "Anything v5", "Cetus-Mix", "AnyLoRA"]
        neg = ANIME_NEGATIVE_PROMPT
        horde_prompt = f"{prompt} ### {neg}"
    else:
        chosen_models = ["Deliberate", "AbsoluteReality", "Dreamshaper"]
        horde_prompt = f"{prompt} ### {GENERAL_NEGATIVE_PROMPT}"

    w, h = image_dimensions(model_id, aspect_ratio, max_dim=512)
    payload = {
        "prompt": horde_prompt,
        "params": {
            "width": w,
            "height": h,
            "steps": 18,
            "cfg_scale": 7.0,
            "sampler_name": "k_euler_a",
            "clip_skip": 2,
            "n": 1,
        },
        "models": chosen_models,
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
    }
    headers = {
        "Content-Type": "application/json",
        "apikey": "0000000000",
        "Client-Agent": "NovaStrike:2.0:local",
        "User-Agent": "Mozilla/5.0",
    }
    req = urllib.request.Request(
        "https://aihorde.net/api/v2/generate/async",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        gid = json.loads(resp.read().decode("utf-8"))["id"]

    status_url = f"https://aihorde.net/api/v2/generate/status/{gid}"
    for poll_idx in range(8):
        time.sleep(5)
        st_req = urllib.request.Request(
            status_url,
            headers={"Client-Agent": "NovaStrike:2.0:local", "User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(st_req, timeout=12) as st_resp:
            st = json.loads(st_resp.read().decode("utf-8"))
        if st.get("done") and st.get("generations"):
            img_val = st["generations"][0].get("img", "")
            if img_val.startswith("http"):
                return _download_data_url(img_val, timeout=25)
            if img_val:
                return f"data:image/webp;base64,{img_val}"
            break
        if poll_idx >= 1 and int(st.get("wait_time") or 0) > 65:
            raise RuntimeError(f"AI Horde navbati uzoq ({st.get('wait_time')}s).")
    raise RuntimeError("AI Horde rasm yaratish vaqti tugadi.")


def call_gemini_image(
    api_key: str, prompt: str, model_id: str = "nova-free", aspect_ratio: str = "1:1"
) -> str:
    """Google Gemini native rasm modellari (gemini-2.5-flash-image) orqali rasm yaratadi."""
    if model_id == "novastrike-vinova-5.4":
        candidates = ["gemini-3-pro-image-preview", "gemini-2.5-flash-image", "gemini-2.0-flash-exp-image-generation"]
    else:
        candidates = ["gemini-2.5-flash-image", "gemini-2.0-flash-exp-image-generation"]

    gen_cfg: dict = {"responseModalities": ["TEXT", "IMAGE"]}
    if aspect_ratio in ("1:1", "9:16", "16:9", "4:3", "3:4"):
        gen_cfg["imageConfig"] = {"aspectRatio": aspect_ratio}

    last_err: Exception | None = None
    for img_model in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{img_model}:generateContent"
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data["candidates"][0]["content"]["parts"]
            for part in parts:
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                    return f"data:{mime};base64,{inline['data']}"
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in (400, 403, 404, 429, 503):
                # Fallback if imageConfig isn't supported on legacy exp model
                if err.code == 400 and "imageConfig" in gen_cfg and img_model != "gemini-2.5-flash-image":
                    gen_cfg = {"responseModalities": ["TEXT", "IMAGE"]}
                continue
            raise
    if last_err is not None:
        raise last_err
    raise RuntimeError("Rasm yaratish modelidan rasm qaytmadi.")


def call_openai_image(api_key: str, prompt: str, model_id: str, aspect_ratio: str = "1:1") -> str:
    """OpenAI API orqali rasm yaratadi va base64 data URL qaytaradi."""
    oa_size = "1024x1792" if aspect_ratio == "9:16" else ("1792x1024" if aspect_ratio == "16:9" else "1024x1024")
    payload = {
        "model": "gpt-image-1" if model_id == "novastrike-vinova-5.4" else "dall-e-3",
        "prompt": prompt,
        "size": oa_size,
        "response_format": "b64_json",
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/images/generations",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    b64 = data["data"][0]["b64_json"]
    return f"data:image/png;base64,{b64}"


def call_free_ai_text(prompt: str, sys_prompt: str, history: list[dict] | None = None) -> str:
    """Tashqi API kaliti bo'lmaganida ham to'liq, jonli va aqlli o'zbekcha AI javob beradi."""
    messages = []
    if sys_prompt:
        messages.append({"role": "system", "content": sys_prompt})
    if history:
        for h in history:
            role = "assistant" if h.get("role") in ("model", "assistant") else "user"
            messages.append({"role": role, "content": str(h.get("content") or "")})
    messages.append({"role": "user", "content": prompt})

    req = urllib.request.Request(
        "https://text.pollinations.ai/",
        data=json.dumps({"messages": messages, "model": "openai"}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8").strip()


def mahalliy_kayfiyat_javobi(prompt: str, mood: str, model_nomi: str, sys_prompt: str = "", history: list[dict] | None = None) -> str:
    """Tashqi API kaliti bo'lmaganida avval bepul neyrotarmoqdan foydalanadi, xatolik bo'lsa mahalliy ohangda javob beradi."""
    try:
        reply = call_free_ai_text(prompt, sys_prompt, history)
        if reply:
            return reply
    except Exception:
        pass

    p_low = prompt.lower()
    if mood == "auto":
        if any(w in p_low for w in ["xafa", "yomon", "charchadim", "siqildim", "yordam"]):
            ohang = "Sizni tushunib turibman, kayfiyatingiz biroz tushkun ko'rinadi — xotirjam bo'ling, birgalikda hal qilamiz."
        elif any(w in p_low for w in ["zo'r", "zor", "rahmat", "xursand", "salom", "qalay"]):
            ohang = "Assalomu alaykum! Kayfiyatingiz a'lo ekanidan xursandman. Sizga qanday yordam bera olaman?"
        elif any(w in p_low for w in ["qisqa", "tez", "lo'nda"]):
            ohang = "Tushunarli, qisqa va lo'nda javob beraman."
        else:
            ohang = f"Savolingiz: '{prompt}'. Sizga mamnuniyat bilan yordam berishga tayyorman!"
    else:
        ohang = f"Tanlangan rejim faol: {prompt}"

    return f"[{model_nomi}] {ohang}"


def detect_chat_image_intent(prompt: str, force_image: bool = False) -> tuple[bool, str, str, str]:
    """Chat xabaridan rasm chizish/yaratish so'rovini, uslubini va formatini aniqlaydi."""
    raw = (prompt or "").strip()
    low = raw.lower()

    # Usul va formatni matndan aniqlash
    style = "auto"
    if any(w in low for w in ("anime", "аним", "manga", "solo leveling", "jin woo", "jin-woo")):
        style = "anime"
    elif any(w in low for w in ("logo", "logotip", "emblem", "логотип")):
        style = "logo"
    elif any(w in low for w in ("3d", "pixar", "blender", "render")):
        style = "3d"
    elif any(w in low for w in ("kiberpank", "cyberpunk", "neon", "киберпанк")):
        style = "cyberpunk"
    elif any(w in low for w in ("real", "foto", "photo", "haqiqiy", "реалист")):
        style = "realistic"

    aspect = "1:1"
    if any(w in low for w in ("9:16", "telefon", "reels", "tiktok", "shorts", "vertikal")):
        aspect = "9:16"
    elif any(w in low for w in ("16:9", "youtube", "keng", "ekran", "desktop", "oboi", "wallpaper")):
        aspect = "16:9"

    # Buyruq prefikslari: /rasm, /img, /image, /draw
    cmd_match = re.match(r"^/(?:rasm|img|image|draw)\b\s*(.*)$", raw, flags=re.I | re.S)
    if cmd_match:
        cleaned = cmd_match.group(1).strip() or raw
        return True, cleaned, style, aspect

    if force_image:
        return True, raw, style, aspect

    # Kod, HTML yoki tahlil savollarini rasm generatsiyasidan ajratamiz
    non_image_cues = (
        "html", "css", "javascript", "python", "kod", "code", "funksiya", "script",
        "tahlil qil", "tushuntir", "nima bor", "nimadan iborat", "o'qi", "tarjima",
        "qanday qilib", "qanaqa qilib", "nima uchun", "nega ",
    )
    if any(c in low for c in non_image_cues):
        return False, raw, style, aspect

    visual_nouns = (
        "rasm", "surat", "logo", "logotip", "avatar", "avatarka", "oboi", "wallpaper",
        "illyustratsiya", "ilustratsiya", "portret", "karikatura", "stiker",
        "kartink", "изображен", "логотип", "рисун", "фото", "image", "picture", "illustration", "artwork",
    )
    create_verbs = (
        "chiz", "yarat", "yasa", "tayyorla", "generatsiya", "qilib ber", "qiber", "bergin", "kerak",
        "draw", "generate", "create", "render", "make me", "нарисуй", "сгенерируй", "создай", "сделай",
    )
    has_noun = any(n in low for n in visual_nouns)
    has_verb = any(v in low for v in create_verbs)
    if has_noun and has_verb:
        return True, raw, style, aspect

    return False, raw, style, aspect


def run_image_generation(
    settings: dict[str, str],
    prompt: str,
    model_id: str,
    aspect_ratio: str = "1:1",
    style: str = "auto",
    resolution: str = "1080p",
    ref_image: dict | None = None,
) -> dict:
    """Rasm yaratish dvigatellari zanjirini ishlatib tayyor rasm va metama'lumotlarni qaytaradi."""
    provider = settings["api_provider"]
    api_key = settings["api_key"]
    hf_token = settings.get("hf_token", "").strip()

    if isinstance(ref_image, dict) and ref_image.get("data"):
        visual_prompt = describe_image_for_stylize(provider, api_key, prompt, style, ref_image)
        if not prompt:
            prompt = f"Avatar stilizatsiya ({style})"
    else:
        visual_prompt = enhance_image_prompt(prompt, model_id, provider, api_key, style=style)

    image_url = None
    engine_used = ""
    last_err: Exception | None = None
    rate_hint = ""

    if provider == "openai" and api_key:
        try:
            image_url = call_openai_image(api_key, visual_prompt, model_id, aspect_ratio=aspect_ratio)
            engine_used = "OpenAI"
        except Exception as err:
            last_err = err
    else:
        engines = []
        if provider == "gemini" and api_key:
            engines.append(("Gemini Native Image", lambda p, m, ar: call_gemini_image(api_key, p, m, aspect_ratio=ar)))
        if hf_token:
            if style == "anime":
                engines.append(("Animagine XL 4.0", lambda p, m, ar: call_animagine_hf_image(p, m, ar, hf_token=hf_token, resolution_mode=resolution)))
            engines.append(("Z-Image Turbo", lambda p, m, ar: call_zimage_hf_image(p, m, ar, hf_token=hf_token, resolution_mode=resolution)))
            engines.append(("HF FLUX Router", lambda p, m, ar: call_hf_router_image(p, m, ar, hf_token=hf_token, resolution_mode=resolution)))
            engines.append(("FLUX.1 Schnell", lambda p, m, ar: call_flux_hf_image(p, m, ar, hf_token=hf_token, resolution_mode=resolution)))
        engines.append(("Pollinations FLUX", lambda p, m, ar: call_free_pollinations_image(p, m, ar, resolution_mode=resolution)))
        if not hf_token:
            if style == "anime":
                engines.append(("Animagine XL 4.0", lambda p, m, ar: call_animagine_hf_image(p, m, ar, hf_token="", resolution_mode=resolution)))
            engines.append(("Z-Image Turbo", lambda p, m, ar: call_zimage_hf_image(p, m, ar, hf_token="", resolution_mode=resolution)))
            engines.append(("FLUX.1 Schnell", lambda p, m, ar: call_flux_hf_image(p, m, ar, hf_token="", resolution_mode=resolution)))
        engines.append(("AI Horde", lambda p, m, ar: call_aihorde_image(p, m, ar, style=style)))

        for eng_name, engine_fn in engines:
            try:
                image_url = engine_fn(visual_prompt, model_id, aspect_ratio)
                if image_url:
                    engine_used = eng_name
                    break
            except Exception as err:
                last_err = err
                msg_s = str(err)
                if "tanaffus:" in msg_s:
                    rate_hint = msg_s
                continue

    if not image_url:
        if rate_hint:
            return {"ok": False, "message": f"{rate_hint} — limitingiz sarflanmadi."}
        if isinstance(last_err, urllib.error.HTTPError):
            return {"ok": False, "message": f"Bepul rasm serverlari hozir band ({last_err.code}). Birozdan so'ng qayta urining — limitingiz sarflanmadi."}
        return {"ok": False, "message": f"Rasm yaratib bo'lmadi: {last_err}. Limitingiz sarflanmadi."}

    image_url, out_w, out_h = finalize_image_quality(
        image_url, aspect_ratio, style, resolution_mode=resolution
    )
    return {
        "ok": True,
        "image_url": image_url,
        "engine": engine_used,
        "visual_prompt": visual_prompt,
        "prompt": prompt,
        "width": out_w,
        "height": out_h,
    }


class AIRequestHandler(BaseHTTPRequestHandler):
    """O'zbekGPT / NOVASTRIKE AI platformasi backend serveri."""

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Session-Token, X-Skip-IP-Reuse")

    def _send_json(self, status_code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _session_token(self) -> str | None:
        return self.headers.get("X-Session-Token")

    def _client_ip(self) -> str:
        cf_ip = (self.headers.get("CF-Connecting-IP") or "").strip()
        if cf_ip:
            return cf_ip
        xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if xff:
            return xff
        return self.client_address[0] if self.client_address else ""

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        clean_path = self.path.split("?", 1)[0]
        if clean_path in ("/", "/index.html", "/novastrikeai"):
            html_bytes = (LOYIHA_PAPKA / "index.html").read_bytes()
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        if clean_path == "/robots.txt":
            host = self.headers.get("Host", "novastrike1.onrender.com")
            proto = "https" if "onrender.com" in host or self.headers.get("X-Forwarded-Proto") == "https" else "http"
            robots = f"User-agent: *\nAllow: /\nSitemap: {proto}://{host}/sitemap.xml\n".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(robots)))
            self.end_headers()
            self.wfile.write(robots)
            return

        if clean_path == "/sitemap.xml":
            host = self.headers.get("Host", "novastrike1.onrender.com")
            proto = "https" if "onrender.com" in host or self.headers.get("X-Forwarded-Proto") == "https" else "http"
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                f'  <url><loc>{proto}://{host}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>\n'
                f'  <url><loc>{proto}://{host}/novastrikeai</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>\n'
                '</urlset>\n'
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(xml)))
            self.end_headers()
            self.wfile.write(xml)
            return

        asset_map = {
            "/sung_jin_woo_bg.jpg": ("sung_jin_woo_bg.jpg", "image/jpeg"),
            "/novastrike_logo.jpg": ("novastrike_logo.jpg", "image/jpeg"),
            "/novastrike_folder.ico": ("novastrike_folder.ico", "image/x-icon"),
            "/favicon.ico": ("novastrike_folder.ico", "image/x-icon"),
        }
        if clean_path in asset_map:
            fname, mime_type = asset_map[clean_path]
            asset_path = LOYIHA_PAPKA / fname
            if not asset_path.exists():
                self._send_json(404, {"error": "Rasm fayli topilmadi"})
                return
            asset_bytes = asset_path.read_bytes()
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", mime_type)
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(asset_bytes)))
            self.end_headers()
            self.wfile.write(asset_bytes)
            return

        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
            return

        if self.path == "/robots.txt":
            proto = self.headers.get("X-Forwarded-Proto", "http")
            host = self.headers.get("Host", "127.0.0.1:8000")
            txt = f"User-agent: *\nAllow: /\nSitemap: {proto}://{host}/sitemap.xml\n".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(txt)))
            self.end_headers()
            self.wfile.write(txt)
            return

        if self.path == "/sitemap.xml":
            proto = self.headers.get("X-Forwarded-Proto", "http")
            host = self.headers.get("Host", "127.0.0.1:8000")
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                f"  <url><loc>{proto}://{host}/</loc><priority>1.0</priority></url>\n"
                "</urlset>\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(xml)))
            self.end_headers()
            self.wfile.write(xml)
            return

        if self.path == "/api/state":
            with _db() as conn:
                settings = get_settings(conn)
                client_ip = self._client_ip()
                skip_ip = self.headers.get("X-Skip-IP-Reuse") == "1"
                current = user_by_token(conn, self._session_token(), client_ip="" if skip_ip else client_ip)
                if current and client_ip and current["last_ip"] != client_ip:
                    conn.execute("UPDATE users SET last_ip = ? WHERE id = ?", (client_ip, current["id"]))
                    conn.commit()
                all_rows = conn.execute(
                    "SELECT id, username, joined_at, is_admin, is_unlimited, is_banned, vip_expires_at, allowed_models, daily_text_used, daily_image_used FROM users ORDER BY id DESC"
                ).fetchall()

                is_admin = bool(current and current["is_admin"])
                active_count = sum(1 for r in all_rows if not r["is_banned"])
                users_list = []
                for r in all_rows:
                    # Ban qilinganlar oddiy foydalanuvchilar ro'yxatidan olib tashlanadi; Admin esa unban qilish uchun ko'radi
                    if r["is_banned"] and not is_admin:
                        continue
                    item = {
                        "id": r["id"],
                        "username": r["username"],
                        "joined_at": r["joined_at"],
                        "is_admin": bool(r["is_admin"]),
                        "is_banned": bool(r["is_banned"]),
                    }
                    # Ruxsatlar va limitlarni boshqarish ma'lumotlari faqat adminga beriladi
                    if is_admin:
                        item["is_unlimited"] = bool(r["is_unlimited"])
                        item["vip_expires_at"] = r["vip_expires_at"]
                        item["allowed_models"] = json.loads(r["allowed_models"])
                        item["daily_text_used"] = r["daily_text_used"]
                        item["daily_image_used"] = r["daily_image_used"]
                    users_list.append(item)

                current_payload = None
                if current:
                    current_payload = {
                        "id": current["id"],
                        "token": current["token"],
                        "username": current["username"],
                        "email": current["email"] if "email" in current.keys() else "",
                        "avatar_url": current["avatar_url"] if "avatar_url" in current.keys() else "",
                        "google_linked": bool(current["google_sub"]) if "google_sub" in current.keys() else False,
                        "joined_at": current["joined_at"],
                        "is_admin": bool(current["is_admin"]),
                        "is_unlimited": bool(current["is_unlimited"]),
                        "is_banned": bool(current["is_banned"]),
                        "vip_expires_at": current["vip_expires_at"],
                        "custom_instructions": current["custom_instructions"] or "",
                        "referral_code": current["referral_code"] or "",
                        "bonus_text": int(current["bonus_text"] or 0),
                        "bonus_image": int(current["bonus_image"] or 0),
                        "streak_days": int(current["streak_days"] or 1),
                        "total_invites": int(current["total_invites"] or 0),
                        "warnings_count": int(current["warnings_count"] or 0),
                        "badges": compute_user_badges(conn, current),
                        "streak_toast": _STREAK_TOASTS.pop(int(current["id"]), ""),
                        "allowed_models": json.loads(current["allowed_models"]),
                        "daily_text_used": current["daily_text_used"],
                        "daily_image_used": current["daily_image_used"],
                    }

                # Haftalik / umumiy Top-10 foydalanuvchilar reytingi
                lb_rows = conn.execute(
                    """
                    SELECT u.id, u.username, u.streak_days, u.total_invites,
                           (SELECT COUNT(*) FROM messages m JOIN conversations c ON c.id = m.conv_id WHERE c.user_id = u.id AND m.role = 'user') AS q_cnt,
                           (SELECT COUNT(*) FROM generated_images g WHERE g.user_id = u.id) AS img_cnt
                    FROM users u
                    WHERE u.is_banned = 0
                    ORDER BY (q_cnt + img_cnt * 2 + u.total_invites * 5 + u.streak_days * 2) DESC, u.id ASC
                    LIMIT 10
                    """
                ).fetchall()
                leaderboard = [
                    {
                        "username": r["username"],
                        "streak": int(r["streak_days"] or 1),
                        "invites": int(r["total_invites"] or 0),
                        "questions": int(r["q_cnt"] or 0),
                        "images": int(r["img_cnt"] or 0),
                        "score": int((r["q_cnt"] or 0) + (r["img_cnt"] or 0) * 2 + (r["total_invites"] or 0) * 5 + (r["streak_days"] or 1) * 2),
                    }
                    for r in lb_rows
                ]

                admin_stats = None
                if is_admin:
                    total_q = conn.execute("SELECT COUNT(*) FROM messages WHERE role = 'user'").fetchone()[0]
                    total_imgs = conn.execute("SELECT COUNT(*) FROM generated_images").fetchone()[0]
                    total_convs = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
                    banned_cnt = sum(1 for r in all_rows if r["is_banned"])
                    model_rows = conn.execute(
                        "SELECT model_id, COUNT(*) AS cnt FROM messages WHERE role = 'user' AND model_id != '' GROUP BY model_id"
                    ).fetchall()
                    by_model = {r["model_id"]: r["cnt"] for r in model_rows}
                    promo_rows = conn.execute(
                        "SELECT id, code, vip_days, vip_hours, grant_unlimited, allowed_models, bonus_text, bonus_image, max_uses, used_count, is_active, is_approved, expires_at, created_at FROM promo_codes ORDER BY id DESC"
                    ).fetchall()
                    log_rows = conn.execute(
                        """
                        SELECT m.id, u.username, m.content, m.model_id, m.created_at
                        FROM messages m
                        JOIN conversations c ON c.id = m.conv_id
                        JOIN users u ON u.id = c.user_id
                        WHERE m.role = 'user'
                        ORDER BY m.id DESC LIMIT 25
                        """
                    ).fetchall()
                    days_labels = [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
                    msg_day_rows = conn.execute(
                        "SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS cnt FROM messages WHERE role = 'user' GROUP BY d"
                    ).fetchall()
                    img_day_rows = conn.execute(
                        "SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS cnt FROM generated_images GROUP BY d"
                    ).fetchall()
                    msg_map = {r["d"]: r["cnt"] for r in msg_day_rows}
                    img_map = {r["d"]: r["cnt"] for r in img_day_rows}
                    daily_activity = [
                        {
                            "date": d,
                            "label": d[5:],
                            "questions": msg_map.get(d, 0),
                            "images": img_map.get(d, 0),
                        }
                        for d in days_labels
                    ]
                    admin_stats = {
                        "total_questions": total_q,
                        "total_images": total_imgs,
                        "total_conversations": total_convs,
                        "banned_users": banned_cnt,
                        "banned_words": settings.get("banned_words", ""),
                        "by_model": by_model,
                        "daily_activity": daily_activity,
                        "recent_logs": [
                            {
                                "id": r["id"],
                                "username": r["username"],
                                "content": r["content"][:160],
                                "model_id": r["model_id"],
                                "created_at": r["created_at"],
                            }
                            for r in log_rows
                        ],
                        "promos": [
                            {
                                "id": p["id"],
                                "code": p["code"],
                                "vip_days": p["vip_days"],
                                "vip_hours": int(p["vip_hours"] or 0),
                                "grant_unlimited": bool(p["grant_unlimited"]),
                                "allowed_models": json.loads(p["allowed_models"]),
                                "bonus_text": p["bonus_text"],
                                "bonus_image": p["bonus_image"],
                                "max_uses": p["max_uses"],
                                "used_count": p["used_count"],
                                "is_active": bool(p["is_active"]),
                                "is_approved": bool(p["is_approved"]),
                                "expires_at": p["expires_at"] or "",
                                "is_expired": bool(
                                    (p["expires_at"] or "").strip()
                                    and datetime.now().strftime("%Y-%m-%d %H:%M") >= (p["expires_at"] or "").strip()
                                ),
                                "created_at": p["created_at"],
                            }
                            for p in promo_rows
                        ],
                    }

                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "pytorch_version": torch.__version__ if torch is not None else "web-lite",
                        "device": QURILMA,
                        "vocab_size": TOKENIZER.vocab_size,
                        "vocab_chars": TOKENIZER.belgilar,
                        "admin_nick": ADMIN_NIK,
                        "admin_phone": ADMIN_TELEFON,
                        "public_url": settings.get("public_url", ""),
                        "site_banner": settings.get("site_banner", ""),
                        "google_client_id": settings.get("google_client_id", ""),
                        "lan_url": f"http://{get_lan_ip()}:{ACTIVE_PORT}",
                        "models": list(MODELLAR.values()),
                        "limits": {
                            "free_text_limit": int(settings["free_text_limit"]),
                            "free_image_limit": int(settings["free_image_limit"]),
                        },
                        "api_configured": bool(
                            settings["api_provider"] != "none" and settings["api_key"]
                        ),
                        "hf_configured": bool(settings.get("hf_token")),
                        "api_provider": settings["api_provider"] if is_admin else None,
                        "current_user": current_payload,
                        "leaderboard": leaderboard,
                        "admin_stats": admin_stats,
                        "site_stats": {
                            "total_users": active_count,
                            "users": users_list,
                        },
                    },
                )
            return

        if self.path == "/api/conversations":
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                convs = conn.execute(
                    "SELECT id, title, is_pinned, folder, updated_at FROM conversations WHERE user_id = ? ORDER BY is_pinned DESC, id DESC LIMIT 40",
                    (user["id"],),
                ).fetchall()
                self._send_json(
                    200,
                    {
                        "conversations": [
                            {
                                "id": c["id"],
                                "title": c["title"],
                                "is_pinned": bool(c["is_pinned"]),
                                "folder": c["folder"] or "umumiy",
                                "updated_at": c["updated_at"],
                            }
                            for c in convs
                        ]
                    },
                )
            return

        if self.path.startswith("/api/conversations/"):
            rest = self.path.split("/api/conversations/", 1)[1].strip("/")
            parts = rest.split("/")
            if parts[0].isdigit():
                conv_id = int(parts[0])
                is_export = len(parts) == 2 and parts[1] == "export"
                with _db() as conn:
                    user = user_by_token(conn, self._session_token())
                    if user is None:
                        self._send_json(401, {"error": "Avval saytga kiring."})
                        return
                    conv = conn.execute(
                        "SELECT id, title, is_pinned, folder, created_at FROM conversations WHERE id = ? AND user_id = ?",
                        (conv_id, user["id"]),
                    ).fetchone()
                    if conv is None:
                        self._send_json(404, {"error": "Chat topilmadi."})
                        return
                    msgs = conn.execute(
                        "SELECT id, role, content, has_image, model_id, created_at FROM messages WHERE conv_id = ? ORDER BY id ASC",
                        (conv_id,),
                    ).fetchall()
                    if is_export:
                        md_lines = [f"# {conv['title']}\nSana: {conv['created_at']}\n"]
                        for m in msgs:
                            who = "Siz" if m["role"] == "user" else f"NOVASTRIKE ({m['model_id'] or 'AI'})"
                            md_lines.append(f"## {who} ({m['created_at']})\n{m['content']}\n")
                        md_bytes = "\n".join(md_lines).encode("utf-8")
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", "text/markdown; charset=utf-8")
                        self.send_header(
                            "Content-Disposition",
                            f'attachment; filename="novastrike-chat-{conv_id}.md"',
                        )
                        self.send_header("Content-Length", str(len(md_bytes)))
                        self.end_headers()
                        self.wfile.write(md_bytes)
                        return

                    self._send_json(
                        200,
                        {
                            "id": conv["id"],
                            "title": conv["title"],
                            "is_pinned": bool(conv["is_pinned"]),
                            "folder": conv["folder"] or "umumiy",
                            "messages": [
                                {
                                    "id": m["id"],
                                    "role": m["role"],
                                    "content": m["content"],
                                    "has_image": bool(m["has_image"]),
                                    "model_id": m["model_id"],
                                    "created_at": m["created_at"],
                                }
                                for m in msgs
                            ],
                        },
                    )
                return

        if self.path == "/api/images":
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                imgs = conn.execute(
                    "SELECT id, prompt, translated_prompt, model_id, aspect_ratio, style, resolution, is_public, likes_count, image_url, created_at FROM generated_images WHERE user_id = ? ORDER BY id DESC LIMIT 24",
                    (user["id"],),
                ).fetchall()
                self._send_json(
                    200,
                    {
                        "images": [
                            {
                                "id": im["id"],
                                "prompt": im["prompt"],
                                "translated_prompt": im["translated_prompt"],
                                "model_id": im["model_id"],
                                "aspect_ratio": im["aspect_ratio"],
                                "style": im["style"],
                                "resolution": im["resolution"] or "standard",
                                "is_public": bool(im["is_public"]),
                                "likes_count": int(im["likes_count"] or 0),
                                "image_url": im["image_url"],
                                "created_at": im["created_at"],
                            }
                            for im in imgs
                        ]
                    },
                )
            return

        if self.path.startswith("/api/images/"):
            img_part = self.path.split("/api/images/", 1)[1].split("?", 1)[0].strip("/")
            if img_part.isdigit():
                img_id = int(img_part)
                with _db() as conn:
                    row = conn.execute("SELECT image_url FROM generated_images WHERE id = ?", (img_id,)).fetchone()
                    if row is None:
                        self.send_error(404, "Rasm topilmadi")
                        return
                    data_url = row["image_url"] or ""
                if data_url.startswith("data:") and ";base64," in data_url:
                    header, b64_data = data_url.split(";base64,", 1)
                    mime = header.replace("data:", "", 1).strip() or "image/jpeg"
                    raw = base64.b64decode(b64_data)
                    self.send_response(200)
                    self._send_cors_headers()
                    self.send_header("Content-Type", mime)
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_error(404, "Rasm formati xato")
                return

        if self.path == "/api/images/public":
            with _db() as conn:
                viewer = user_by_token(conn, self._session_token())
                viewer_id = int(viewer["id"]) if viewer else 0
                liked_ids = set()
                if viewer_id:
                    lk_rows = conn.execute(
                        "SELECT image_id FROM image_likes WHERE user_id = ?", (viewer_id,)
                    ).fetchall()
                    liked_ids = {int(r["image_id"]) for r in lk_rows}
                pub_imgs = conn.execute(
                    """
                    SELECT g.id, g.user_id, g.prompt, g.model_id, g.aspect_ratio, g.style, g.resolution, g.likes_count, g.image_url, g.created_at, u.username
                    FROM generated_images g
                    JOIN users u ON u.id = g.user_id
                    WHERE g.is_public = 1 AND u.is_banned = 0
                    ORDER BY g.likes_count DESC, g.id DESC LIMIT 36
                    """
                ).fetchall()
                self._send_json(
                    200,
                    {
                        "images": [
                            {
                                "id": im["id"],
                                "username": im["username"],
                                "prompt": im["prompt"],
                                "model_id": im["model_id"],
                                "aspect_ratio": im["aspect_ratio"],
                                "style": im["style"],
                                "resolution": im["resolution"] or "standard",
                                "likes_count": int(im["likes_count"] or 0),
                                "liked_by_me": int(im["id"]) in liked_ids,
                                "is_mine": bool(viewer and int(im["user_id"]) == int(viewer["id"])),
                                "image_url": im["image_url"],
                                "created_at": im["created_at"],
                            }
                            for im in pub_imgs
                        ]
                    },
                )
            return

        self._send_json(404, {"error": "Yo'l topilmadi"})

    def do_POST(self) -> None:
        if self.path == "/api/auth/google":
            data = self._read_json()
            credential = (data.get("credential") or "").strip()
            if not credential:
                self._send_json(400, {"error": "Google token yuborilmadi."})
                return
            with _db() as conn:
                settings = get_settings(conn)
                expected_aud = (settings.get("google_client_id") or os.environ.get("GOOGLE_CLIENT_ID", "")).strip()
                if not expected_aud:
                    self._send_json(400, {"error": "Google Client ID Admin panelda sozlanmagan."})
                    return

                try:
                    verify_url = "https://oauth2.googleapis.com/tokeninfo?id_token=" + urllib.parse.quote(credential, safe="")
                    req = urllib.request.Request(verify_url, headers={"User-Agent": "NOVASTRIKE-Auth"})
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        info = json.loads(resp.read().decode("utf-8"))
                except Exception as err:
                    self._send_json(401, {"error": f"Google token tekshirilmadi: {err}"})
                    return

                if info.get("aud") != expected_aud:
                    self._send_json(401, {"error": "Google Client ID mos kelmadi."})
                    return
                g_sub = str(info.get("sub") or "").strip()
                g_email = str(info.get("email") or "").strip().lower()
                g_name = str(info.get("name") or "").strip()[:32] or (g_email.split("@")[0][:32] if g_email else "Google User")
                g_pic = str(info.get("picture") or "").strip()
                email_ok = str(info.get("email_verified", "")).lower() in ("true", "1")
                if not g_sub or not g_email or not email_ok:
                    self._send_json(401, {"error": "Google hisobining emaili tasdiqlanmagan."})
                    return

                client_ip = self._client_ip()
                existing = conn.execute(
                    "SELECT * FROM users WHERE google_sub = ? OR (email != '' AND lower(email) = ?) LIMIT 1",
                    (g_sub, g_email),
                ).fetchone()

                if existing is not None:
                    if existing["is_banned"] and not existing["is_admin"]:
                        self._send_json(
                            403,
                            {"banned": True, "error": f"Siz saytdan chiqarilgansiz (BAN). Admin Telegram: {ADMIN_TELEFON}."},
                        )
                        return
                    conn.execute(
                        "UPDATE users SET google_sub = ?, email = ?, avatar_url = ?, last_ip = ? WHERE id = ?",
                        (g_sub, g_email, g_pic, client_ip, existing["id"]),
                    )
                    conn.commit()
                    refreshed = refresh_daily_limits(
                        conn, conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
                    )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "token": refreshed["token"],
                            "username": refreshed["username"],
                            "email": refreshed["email"],
                            "avatar_url": refreshed["avatar_url"],
                            "is_new": False,
                        },
                    )
                    return

                # Agar mehmon foydalanuvchi o'z akkauntini Google ga ulayotgan bo'lsa
                cur_tok = self._session_token()
                cur_user = conn.execute("SELECT * FROM users WHERE token = ?", (cur_tok,)).fetchone() if cur_tok else None
                if cur_user is not None and not (cur_user["google_sub"] or "").strip():
                    new_uname = g_name if cur_user["username"] in ("Mehmon", "") else cur_user["username"]
                    conn.execute(
                        "UPDATE users SET google_sub = ?, email = ?, avatar_url = ?, username = ?, last_ip = ? WHERE id = ?",
                        (g_sub, g_email, g_pic, new_uname, client_ip, cur_user["id"]),
                    )
                    conn.commit()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "token": cur_user["token"],
                            "username": new_uname,
                            "email": g_email,
                            "avatar_url": g_pic,
                            "is_new": False,
                            "linked": True,
                        },
                    )
                    return

                token = secrets.token_urlsafe(24)
                vaqt = hozirgi_vaqt()
                bugun = bugungi_sana()
                ref_code = generate_ref_code(conn)
                conn.execute(
                    """
                    INSERT INTO users (token, username, joined_at, is_admin, is_unlimited, allowed_models, last_reset_date, last_ip, referral_code, referred_by, bonus_text, bonus_image, streak_days, last_streak_date, google_sub, email, avatar_url)
                    VALUES (?, ?, ?, 0, 0, '["nova-free"]', ?, ?, ?, 0, 0, 0, 1, ?, ?, ?, ?)
                    """,
                    (token, g_name, vaqt, bugun, client_ip, ref_code, bugun, g_sub, g_email, g_pic),
                )
                conn.commit()
            self._send_json(
                200,
                {
                    "ok": True,
                    "token": token,
                    "username": g_name,
                    "email": g_email,
                    "avatar_url": g_pic,
                    "is_new": True,
                },
            )
            return

        if self.path == "/api/register":
            data = self._read_json()
            username = (data.get("username") or "").strip()[:32]
            if not username:
                username = "Mehmon"
            ref_in = (data.get("ref") or "").strip().upper()

            token = secrets.token_urlsafe(24)
            vaqt = hozirgi_vaqt()
            bugun = bugungi_sana()
            client_ip = self._client_ip()

            with _db() as conn:
                if client_ip and client_ip not in ("127.0.0.1", "::1"):
                    banned_ip = conn.execute(
                        "SELECT id FROM users WHERE last_ip = ? AND is_banned = 1 AND is_admin = 0 LIMIT 1",
                        (client_ip,),
                    ).fetchone()
                    if banned_ip is not None:
                        self._send_json(
                            403,
                            {
                                "banned": True,
                                "error": f"Siz saytdan chiqarilgansiz (BAN). Admin Telegram: {ADMIN_TELEFON}.",
                            },
                        )
                        return

                    # Bitta qurilmadan faqat bitta hisob (qaytadan yangi profil ochib limit aylanmasligi uchun)
                    existing_user = conn.execute(
                        "SELECT * FROM users WHERE last_ip = ? ORDER BY id ASC LIMIT 1",
                        (client_ip,),
                    ).fetchone()
                    if existing_user is not None:
                        existing_user = refresh_daily_limits(conn, existing_user)
                        self._send_json(
                            200,
                            {
                                "token": existing_user["token"],
                                "username": existing_user["username"],
                                "joined_at": existing_user["joined_at"],
                                "referral_bonus": False,
                                "reused_session": True,
                            },
                        )
                        return

                ref_code = generate_ref_code(conn)
                referred_by = 0
                start_bonus_text = 0
                start_bonus_img = 0
                if ref_in:
                    inviter = conn.execute(
                        "SELECT id, last_ip FROM users WHERE referral_code = ? AND is_banned = 0 LIMIT 1",
                        (ref_in,),
                    ).fetchone()
                    if inviter is not None:
                        same_ip = bool(
                            client_ip
                            and client_ip not in ("127.0.0.1", "::1")
                            and inviter["last_ip"] == client_ip
                        )
                        if not same_ip:
                            referred_by = int(inviter["id"])
                            start_bonus_text = 5
                            start_bonus_img = 2
                            conn.execute(
                                "UPDATE users SET bonus_text = bonus_text + 5, bonus_image = bonus_image + 2, total_invites = total_invites + 1 WHERE id = ?",
                                (referred_by,),
                            )

                conn.execute(
                    """
                    INSERT INTO users (token, username, joined_at, is_admin, is_unlimited, allowed_models, last_reset_date, last_ip, referral_code, referred_by, bonus_text, bonus_image, streak_days, last_streak_date)
                    VALUES (?, ?, ?, 0, 0, '["nova-free"]', ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        token,
                        username,
                        vaqt,
                        bugun,
                        client_ip,
                        ref_code,
                        referred_by,
                        start_bonus_text,
                        start_bonus_img,
                        bugun,
                    ),
                )
                conn.commit()
            self._send_json(
                200,
                {
                    "token": token,
                    "username": username,
                    "joined_at": vaqt,
                    "referral_bonus": referred_by > 0,
                },
            )
            return

        if self.path == "/api/profile":
            data = self._read_json()
            has_name = "username" in data
            has_ci = "custom_instructions" in data
            username = (data.get("username") or "").strip()[:32]
            if has_name and not username and not has_ci:
                self._send_json(400, {"error": "Yangi nik bo'sh bo'lishi mumkin emas."})
                return
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                if user["is_banned"] and not user["is_admin"]:
                    self._send_json(403, {"banned": True, "error": "Siz saytdan chiqarilgansiz (BAN)."})
                    return
                new_name = username if (has_name and username) else user["username"]
                new_ci = (
                    str(data.get("custom_instructions") or "").strip()[:800]
                    if has_ci
                    else (user["custom_instructions"] or "")
                )
                conn.execute(
                    "UPDATE users SET username = ?, custom_instructions = ? WHERE id = ?",
                    (new_name, new_ci, user["id"]),
                )
                conn.commit()
            self._send_json(200, {"ok": True, "username": new_name, "custom_instructions": new_ci})
            return

        if self.path == "/api/tokenize":
            data = self._read_json()
            text = data.get("text", "")
            items = [
                {
                    "char": ch,
                    "id": TOKENIZER.stoi[ch] if ch in TOKENIZER.stoi else None,
                    "known": ch in TOKENIZER.stoi,
                }
                for ch in text
            ]
            self._send_json(200, {"items": items})
            return

        if self.path == "/api/conversations/delete":
            data = self._read_json()
            conv_id = int(data.get("conv_id", 0))
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                conn.execute("DELETE FROM messages WHERE conv_id = ? AND conv_id IN (SELECT id FROM conversations WHERE user_id = ?)", (conv_id, user["id"]))
                conn.execute("DELETE FROM conversations WHERE id = ? AND user_id = ?", (conv_id, user["id"]))
                conn.commit()
            self._send_json(200, {"ok": True})
            return

        if self.path == "/api/conversations/pin":
            data = self._read_json()
            conv_id = int(data.get("conv_id", 0))
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                row = conn.execute(
                    "SELECT is_pinned FROM conversations WHERE id = ? AND user_id = ?",
                    (conv_id, user["id"]),
                ).fetchone()
                if row is None:
                    self._send_json(404, {"error": "Chat topilmadi."})
                    return
                new_pin = 0 if row["is_pinned"] else 1
                conn.execute("UPDATE conversations SET is_pinned = ? WHERE id = ? AND user_id = ?", (new_pin, conv_id, user["id"]))
                conn.commit()
            self._send_json(200, {"ok": True, "is_pinned": bool(new_pin)})
            return

        if self.path == "/api/conversations/rename":
            data = self._read_json()
            conv_id = int(data.get("conv_id", 0))
            title = (data.get("title") or "").strip()[:50]
            if not title:
                self._send_json(400, {"error": "Chat nomi bo'sh bo'lishi mumkin emas."})
                return
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                conn.execute("UPDATE conversations SET title = ? WHERE id = ? AND user_id = ?", (title, conv_id, user["id"]))
                conn.commit()
            self._send_json(200, {"ok": True, "title": title})
            return

        if self.path == "/api/conversations/folder":
            data = self._read_json()
            conv_id = int(data.get("conv_id", 0))
            folder = (data.get("folder") or "umumiy").strip().lower()
            if folder not in ("umumiy", "ish", "oqish", "kod"):
                folder = "umumiy"
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                conn.execute("UPDATE conversations SET folder = ? WHERE id = ? AND user_id = ?", (folder, conv_id, user["id"]))
                conn.commit()
            self._send_json(200, {"ok": True, "folder": folder})
            return

        if self.path == "/api/images/publish":
            data = self._read_json()
            img_id = int(data.get("image_id", 0))
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                row = conn.execute("SELECT is_public FROM generated_images WHERE id = ? AND user_id = ?", (img_id, user["id"])).fetchone()
                if row is None:
                    self._send_json(404, {"error": "Rasm topilmadi."})
                    return
                new_pub = 0 if row["is_public"] else 1
                conn.execute("UPDATE generated_images SET is_public = ? WHERE id = ? AND user_id = ?", (new_pub, img_id, user["id"]))
                conn.commit()
            self._send_json(200, {"ok": True, "is_public": bool(new_pub)})
            return

        if self.path == "/api/images/like":
            data = self._read_json()
            img_id = int(data.get("image_id", 0))
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Layk bosish uchun saytga kiring."})
                    return
                img = conn.execute("SELECT id FROM generated_images WHERE id = ? AND is_public = 1", (img_id,)).fetchone()
                if img is None:
                    self._send_json(404, {"error": "Rasm topilmadi."})
                    return
                ex = conn.execute("SELECT id FROM image_likes WHERE image_id = ? AND user_id = ?", (img_id, user["id"])).fetchone()
                if ex:
                    conn.execute("DELETE FROM image_likes WHERE id = ?", (ex["id"],))
                    liked = False
                else:
                    conn.execute("INSERT INTO image_likes (image_id, user_id, created_at) VALUES (?, ?, ?)", (img_id, user["id"], hozirgi_vaqt()))
                    liked = True
                cnt = conn.execute("SELECT COUNT(*) FROM image_likes WHERE image_id = ?", (img_id,)).fetchone()[0]
                conn.execute("UPDATE generated_images SET likes_count = ? WHERE id = ?", (cnt, img_id))
                conn.commit()
            self._send_json(200, {"ok": True, "liked": liked, "likes_count": int(cnt)})
            return

        if self.path == "/api/images/delete":
            data = self._read_json()
            img_id = int(data.get("image_id", 0))
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Rasmni o'chirish uchun saytga kiring."})
                    return
                row = conn.execute(
                    "SELECT id, user_id FROM generated_images WHERE id = ?",
                    (img_id,),
                ).fetchone()
                if row is None:
                    self._send_json(404, {"error": "Rasm topilmadi."})
                    return
                if int(row["user_id"]) != int(user["id"]) and not bool(user["is_admin"]):
                    self._send_json(403, {"error": "Faqat o'zingiz yaratgan rasmni o'chira olasiz."})
                    return
                conn.execute("DELETE FROM image_likes WHERE image_id = ?", (img_id,))
                conn.execute("DELETE FROM generated_images WHERE id = ?", (img_id,))
                conn.commit()
            self._send_json(200, {"ok": True, "deleted_id": img_id})
            return

        if self.path == "/api/translate":
            data = self._read_json()
            text = (data.get("text") or "").strip()[:6000]
            src = (data.get("src") or "auto").strip()
            tgt = (data.get("tgt") or "en").strip()
            if not text:
                self._send_json(400, {"error": "Tarjima qilish uchun matn kiriting."})
                return
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                if user["is_banned"] and not user["is_admin"]:
                    self._send_json(403, {"banned": True, "error": "Siz saytdan chiqarilgansiz (BAN)."})
                    return
                settings = get_settings(conn)
                try:
                    translated = translate_text_with_ai(settings["api_provider"], settings["api_key"], text, src, tgt)
                except Exception as err:
                    self._send_json(502, {"error": str(err)})
                    return
            self._send_json(200, {"translated": translated})
            return

        if self.path == "/api/promo/redeem":
            data = self._read_json()
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                if user["is_banned"] and not user["is_admin"]:
                    self._send_json(403, {"banned": True, "error": "Siz saytdan chiqarilgansiz (BAN)."})
                    return
                ok, msg = redeem_promo_for_user(conn, user, data.get("code", ""))
            if not ok:
                self._send_json(400, {"error": msg})
                return
            self._send_json(200, {"ok": True, "message": msg})
            return

        if self.path == "/api/chat":
            data = self._read_json()
            prompt = (data.get("prompt") or "").strip()
            model_id = data.get("model_id", "nova-free")
            mood = data.get("mood", "auto")
            ai_role = data.get("ai_role", "general")
            conv_id = data.get("conv_id")
            attachment = data.get("attachment")
            incognito = bool(data.get("incognito"))
            folder = (data.get("folder") or "umumiy").strip().lower()
            if folder not in ("umumiy", "ish", "oqish", "kod"):
                folder = "umumiy"

            if not prompt and not attachment:
                self._send_json(400, {"error": "Bo'sh xabar yuborib bo'lmaydi."})
                return
            if not prompt and attachment:
                prompt = "Ushbu rasm/faylni tahlil qilib tushuntirib ber."

            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga nik bilan kiring."})
                    return

                if user["is_banned"] and not user["is_admin"]:
                    self._send_json(
                        403,
                        {
                            "banned": True,
                            "error": f"Siz Admin tomonidan bloklangansiz (BAN). Murojaat uchun Telegram: {ADMIN_TELEFON}.",
                        },
                    )
                    return

                # Maxfiy buyruqni tekshirish: admin_nova_boss (To'liq va umrbod cheksiz Admin)
                if prompt.strip() == MAXFIY_ADMIN_BUYRUQ or prompt.strip() == f"/{MAXFIY_ADMIN_BUYRUQ}":
                    all_model_ids = json.dumps(list(MODELLAR.keys()))
                    conn.execute(
                        """
                        UPDATE users
                        SET is_admin = 1, is_unlimited = 1, allowed_models = ?
                        WHERE id = ?
                        """,
                        (all_model_ids, user["id"]),
                    )
                    conn.commit()
                    self._send_json(
                        200,
                        {
                            "secret_unlocked": True,
                            "reply": (
                                "👑 Bosh Admin tasdiqlandi! Sizda barcha cheksiz imkoniyatlar, barcha modellar "
                                "hamda to'liq Admin boshqaruv paneli ochildi."
                            ),
                            "token_ids": [],
                        },
                    )
                    return

                # Eski buyruq: /NOVASTRIKE — 7 kunlik cheksiz VIP imkoniyati (bir martalik)
                if prompt.strip() == ESKI_PROMO_BUYRUQ or prompt.strip() == "NOVASTRIKE":
                    already_used = conn.execute(
                        "SELECT 1 FROM promo_redemptions pr JOIN promo_codes pc ON pc.id = pr.promo_id WHERE pc.code = 'NOVASTRIKE' AND pr.user_id = ?",
                        (user["id"],),
                    ).fetchone()
                    if already_used:
                        self._send_json(
                            200,
                            {
                                "reply": "Siz bu promokoddan foydalanib bo'lgansiz.",
                                "token_ids": [],
                            },
                        )
                        return

                    # NOVASTRIKE promo_codes jadvalida borligini ta'minlash
                    promo_row = conn.execute("SELECT * FROM promo_codes WHERE code = 'NOVASTRIKE'").fetchone()
                    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
                    if promo_row is None:
                        conn.execute(
                            """
                            INSERT INTO promo_codes (code, vip_days, vip_hours, grant_unlimited, allowed_models, bonus_text, bonus_image, max_uses, used_count, is_active, is_approved, created_at)
                            VALUES ('NOVASTRIKE', 7, 0, 1, ?, 0, 0, 999999, 0, 1, 1, ?)
                            """,
                            (json.dumps(list(MODELLAR.keys())), now_str),
                        )
                        conn.commit()
                        promo_row = conn.execute("SELECT * FROM promo_codes WHERE code = 'NOVASTRIKE'").fetchone()

                    all_model_ids = json.dumps(list(MODELLAR.keys()))
                    exp_date = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
                    conn.execute(
                        """
                        UPDATE users
                        SET is_unlimited = 1, vip_expires_at = ?, allowed_models = ?
                        WHERE id = ?
                        """,
                        (exp_date, all_model_ids, user["id"]),
                    )
                    conn.execute(
                        "INSERT OR IGNORE INTO promo_redemptions (promo_id, user_id, redeemed_at) VALUES (?, ?, ?)",
                        (promo_row["id"], user["id"], now_str),
                    )
                    conn.execute(
                        "UPDATE promo_codes SET used_count = used_count + 1 WHERE id = ?",
                        (promo_row["id"],),
                    )
                    conn.commit()
                    self._send_json(
                        200,
                        {
                            "secret_unlocked": True,
                            "reply": (
                                f"🎉 /NOVASTRIKE promokodi qabul qilindi! Sizga 7 kunga barcha modellar va "
                                f"cheksiz imkoniyatlar berildi (Muddati: {exp_date} gacha)."
                            ),
                            "token_ids": [],
                        },
                    )
                    return

                if model_id not in MODELLAR:
                    self._send_json(400, {"error": "Noma'lum model tanlandi."})
                    return

                allowed = json.loads(user["allowed_models"])
                is_admin = bool(user["is_admin"])
                is_unlimited = bool(user["is_unlimited"])

                if not is_admin and model_id not in allowed:
                    self._send_json(
                        403,
                        {
                            "locked": True,
                            "error": (
                                f"{MODELLAR[model_id]['nomi']} pulli model va siz uchun bloklangan. "
                                f"Ruxsat olish uchun Admindan so'rab oling (Telegram: {ADMIN_TELEFON})."
                            ),
                        },
                    )
                    return

                settings = get_settings(conn)
                hit_bad, bad_code, bad_msg = check_forbidden_words(conn, user, prompt, settings)
                if hit_bad:
                    self._send_json(bad_code, {"banned": bad_code == 403, "error": bad_msg})
                    return

                # Chatning o'zida rasm chizish so'rovini tekshirish
                force_img = bool(data.get("force_image", False))
                is_img_req, img_prompt_clean, img_style, img_aspect = detect_chat_image_intent(prompt, force_image=force_img)
                if is_img_req:
                    img_limit = int(settings["free_image_limit"])
                    bonus_img = int(user["bonus_image"] or 0)
                    if not is_admin and not is_unlimited and user["daily_image_used"] >= img_limit and bonus_img <= 0:
                        self._send_json(
                            429,
                            {
                                "limit_reached": True,
                                "error": f"Kunlik rasm limitingiz tugadi ({img_limit}/{img_limit}).",
                            },
                        )
                        return

                    ref_img_att = None
                    if isinstance(attachment, dict) and attachment.get("kind") == "image" and attachment.get("data"):
                        ref_img_att = {
                            "mime_type": str(attachment.get("mime_type", "image/jpeg")),
                            "data": str(attachment.get("data")),
                        }
                    try:
                        gen_res = run_image_generation(
                            settings,
                            img_prompt_clean,
                            model_id,
                            aspect_ratio=img_aspect,
                            style=img_style,
                            resolution="1080p",
                            ref_image=ref_img_att,
                        )
                    except Exception as err:
                        self._send_json(400, {"error": str(err)})
                        return

                    if not gen_res.get("ok"):
                        self._send_json(200, {"reply": gen_res.get("message", "Rasm yaratib bo'lmadi."), "model_nomi": MODELLAR[model_id]["nomi"], "token_ids": []})
                        return

                    now_ts = hozirgi_vaqt()
                    cur_img = conn.execute(
                        """
                        INSERT INTO generated_images (user_id, prompt, translated_prompt, model_id, aspect_ratio, style, resolution, is_public, image_url, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, '1080p', 0, ?, ?)
                        """,
                        (user["id"], gen_res["prompt"], gen_res["visual_prompt"], model_id, img_aspect, img_style, gen_res["image_url"], now_ts),
                    )
                    new_img_id = int(cur_img.lastrowid or 0)
                    conn.execute(
                        "DELETE FROM generated_images WHERE user_id = ? AND id NOT IN (SELECT id FROM generated_images WHERE user_id = ? ORDER BY id DESC LIMIT 24)",
                        (user["id"], user["id"]),
                    )
                    if not is_admin and not is_unlimited:
                        if user["daily_image_used"] < img_limit:
                            conn.execute("UPDATE users SET daily_image_used = daily_image_used + 1 WHERE id = ?", (user["id"],))
                        elif bonus_img > 0:
                            conn.execute("UPDATE users SET bonus_image = MAX(0, bonus_image - 1) WHERE id = ?", (user["id"],))

                    reply_txt = f"[NOVA_IMAGE:{new_img_id}|{gen_res['width']}x{gen_res['height']}|{gen_res['engine']}]\n🎨 Rasm tayyor ({gen_res['width']}×{gen_res['height']}px)."
                    user_msg_id = 0
                    model_msg_id = 0
                    active_conv_id = 0 if incognito else (int(conv_id) if str(conv_id or "").isdigit() else 0)
                    if not incognito:
                        if not active_conv_id:
                            title_clean = prompt.replace("\n", " ").strip()[:42] or "Rasm suhbati"
                            c_cur = conn.execute(
                                "INSERT INTO conversations (user_id, title, folder, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                                (user["id"], title_clean, folder, now_ts, now_ts),
                            )
                            active_conv_id = c_cur.lastrowid
                        else:
                            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_ts, active_conv_id))
                        u_cur = conn.execute(
                            "INSERT INTO messages (conv_id, role, content, has_image, model_id, created_at) VALUES (?, 'user', ?, 0, ?, ?)",
                            (active_conv_id, prompt, model_id, now_ts),
                        )
                        user_msg_id = u_cur.lastrowid
                        m_cur = conn.execute(
                            "INSERT INTO messages (conv_id, role, content, has_image, model_id, created_at) VALUES (?, 'model', ?, 1, ?, ?)",
                            (active_conv_id, reply_txt, model_id, now_ts),
                        )
                        model_msg_id = m_cur.lastrowid
                    conn.commit()
                    self._send_json(
                        200,
                        {
                            "reply": reply_txt,
                            "image_ready": True,
                            "image_id": new_img_id,
                            "image_url": gen_res["image_url"],
                            "width": gen_res["width"],
                            "height": gen_res["height"],
                            "engine": gen_res["engine"],
                            "model_nomi": MODELLAR[model_id]["nomi"],
                            "conv_id": active_conv_id,
                            "user_msg_id": user_msg_id,
                            "model_msg_id": model_msg_id,
                            "token_ids": [],
                        },
                    )
                    return

                text_limit = int(settings["free_text_limit"])
                bonus_text = int(user["bonus_text"] or 0)
                if not is_admin and not is_unlimited and user["daily_text_used"] >= text_limit and bonus_text <= 0:
                    self._send_json(
                        429,
                        {
                            "limit_reached": True,
                            "error": (
                                f"Kunlik matn limitingiz tugadi ({text_limit}/{text_limit}). "
                                f"Cheksiz ruxsat yoki promokod uchun Admindan so'rang (Telegram: {ADMIN_TELEFON})."
                            ),
                        },
                    )
                    return

                token_ids = [TOKENIZER.stoi[ch] for ch in prompt if ch in TOKENIZER.stoi]
                sys_prompt = kayfiyat_yoriqnomasi(
                    mood, model_id, ai_role, custom_instructions=user["custom_instructions"] or ""
                )
                provider = settings["api_provider"]
                api_key = settings["api_key"]

                # Fayl, PDF/DOCX, rasm yoki URL kontekstini tayyorlash
                image_att = None
                effective_prompt = prompt
                has_img_flag = 0
                display_user_msg = prompt
                if isinstance(attachment, dict) and attachment.get("data"):
                    kind = attachment.get("kind", "")
                    att_name = str(attachment.get("name", "fayl"))[:80]
                    if kind == "image":
                        raw_b64 = str(attachment["data"])
                        if len(raw_b64) > 6_500_000:
                            self._send_json(400, {"error": "Rasm hajmi juda katta (maksimal 4.5 MB)."})
                            return
                        image_att = {
                            "mime_type": str(attachment.get("mime_type", "image/jpeg")),
                            "data": raw_b64,
                        }
                        has_img_flag = 1
                        display_user_msg = f"[📷 Rasm: {att_name}]\n{prompt}"
                    elif kind in ("pdf", "docx"):
                        try:
                            doc_text = extract_document_text(kind, str(attachment["data"]), att_name)
                        except ValueError as err:
                            self._send_json(400, {"error": str(err)})
                            return
                        if doc_text:
                            effective_prompt = f"[Yuklangan {kind.upper()} hujjat: {att_name}]\n{doc_text}\n\nFoydalanuvchi savoli: {prompt}"
                            display_user_msg = f"[📑 {kind.upper()}: {att_name}]\n{prompt}"
                        elif kind == "pdf" and provider == "gemini" and api_key:
                            image_att = {"mime_type": "application/pdf", "data": str(attachment["data"])}
                            display_user_msg = f"[📑 PDF: {att_name}]\n{prompt}"
                        else:
                            self._send_json(400, {"error": f"Hujjat ({att_name}) ichidan matn ajratib bo'lmadi."})
                            return
                    elif kind == "text":
                        txt_data = str(attachment["data"])[:18000]
                        effective_prompt = f"[Yuklangan fayl: {att_name}]\n{txt_data}\n\nFoydalanuvchi savoli: {prompt}"
                        display_user_msg = f"[📄 Fayl: {att_name}]\n{prompt}"

                # Agar xabarda URL havola bo'lsa, ochiq sahifa matnini qo'shamiz
                used_urls: list[str] = []
                if data.get("read_urls", True) and "http" in prompt.lower():
                    effective_prompt, used_urls = inject_url_context(effective_prompt)

                # Suhbat xotirasini yuklash (Incognito rejimda baza saqlanmaydi!)
                ctx_limit = 6 if model_id == "nova-free" else (14 if model_id == "nova-st-5.2" else 30)
                active_conv_id = 0 if incognito else (int(conv_id) if str(conv_id or "").isdigit() else 0)
                truncate_msg_id = int(data.get("truncate_from_msg_id") or 0)
                history: list[dict] = []
                if incognito:
                    raw_ch = data.get("client_history")
                    if isinstance(raw_ch, list):
                        history = [
                            {"role": "model" if h.get("role") == "model" else "user", "content": str(h.get("content") or "")[:4000]}
                            for h in raw_ch[-ctx_limit:]
                            if str(h.get("content") or "").strip()
                        ]
                elif active_conv_id:
                    own_conv = conn.execute(
                        "SELECT id FROM conversations WHERE id = ? AND user_id = ?",
                        (active_conv_id, user["id"]),
                    ).fetchone()
                    if own_conv:
                        if truncate_msg_id > 0:
                            conn.execute(
                                "DELETE FROM messages WHERE conv_id = ? AND id >= ?",
                                (active_conv_id, truncate_msg_id),
                            )
                        hist_rows = conn.execute(
                            "SELECT role, content FROM messages WHERE conv_id = ? ORDER BY id DESC LIMIT ?",
                            (active_conv_id, ctx_limit),
                        ).fetchall()
                        history = [{"role": r["role"], "content": r["content"]} for r in reversed(hist_rows)]
                    else:
                        active_conv_id = 0

                try:
                    if provider == "gemini" and api_key:
                        reply = call_gemini_text(
                            api_key, model_id, effective_prompt, sys_prompt, history=history, image_att=image_att
                        )
                    elif provider == "openai" and api_key:
                        reply = call_openai_text(
                            api_key, model_id, effective_prompt, sys_prompt, history=history, image_att=image_att
                        )
                    else:
                        reply = mahalliy_kayfiyat_javobi(
                            prompt, mood, MODELLAR[model_id]["nomi"], sys_prompt=sys_prompt, history=history
                        )
                except urllib.error.HTTPError as err:
                    detail = err.read().decode("utf-8", errors="ignore")[:300]
                    self._send_json(502, {"error": f"AI API xatoligi ({err.code}): {detail}"})
                    return
                except Exception as err:
                    self._send_json(502, {"error": f"AI ulanishida xatolik: {err}"})
                    return

                user_msg_id = 0
                model_msg_id = 0
                if not incognito:
                    now_ts = hozirgi_vaqt()
                    if not active_conv_id:
                        title_clean = prompt.replace("\n", " ").strip()[:42] or "Yangi chat"
                        cur = conn.execute(
                            "INSERT INTO conversations (user_id, title, folder, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                            (user["id"], title_clean, folder, now_ts, now_ts),
                        )
                        active_conv_id = cur.lastrowid
                    else:
                        conn.execute(
                            "UPDATE conversations SET updated_at = ? WHERE id = ?",
                            (now_ts, active_conv_id),
                        )

                    u_cur = conn.execute(
                        "INSERT INTO messages (conv_id, role, content, has_image, model_id, created_at) VALUES (?, 'user', ?, ?, ?, ?)",
                        (active_conv_id, display_user_msg, has_img_flag, model_id, now_ts),
                    )
                    user_msg_id = u_cur.lastrowid
                    m_cur = conn.execute(
                        "INSERT INTO messages (conv_id, role, content, has_image, model_id, created_at) VALUES (?, 'model', ?, 0, ?, ?)",
                        (active_conv_id, reply, model_id, now_ts),
                    )
                    model_msg_id = m_cur.lastrowid

                if not is_admin and not is_unlimited:
                    if user["daily_text_used"] < text_limit:
                        conn.execute(
                            "UPDATE users SET daily_text_used = daily_text_used + 1 WHERE id = ?",
                            (user["id"],),
                        )
                    elif bonus_text > 0:
                        conn.execute(
                            "UPDATE users SET bonus_text = MAX(0, bonus_text - 1) WHERE id = ?",
                            (user["id"],),
                        )
                conn.commit()

                self._send_json(
                    200,
                    {
                        "reply": reply,
                        "conv_id": active_conv_id,
                        "incognito": incognito,
                        "user_msg_id": user_msg_id,
                        "model_msg_id": model_msg_id,
                        "used_urls": used_urls,
                        "model_nomi": MODELLAR[model_id]["nomi"],
                        "token_ids": token_ids,
                    },
                )
            return

        if self.path == "/api/enhance-image-prompt":
            data = self._read_json()
            prompt = (data.get("prompt") or "").strip()
            model_id = data.get("model_id", "nova-free")
            style = data.get("style", "auto")
            if style not in IMAGE_STYLE_MAP:
                style = "auto"
            if not prompt:
                self._send_json(400, {"error": "Avval rasm g'oyasini yozing."})
                return
            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga kiring."})
                    return
                settings = get_settings(conn)
                enhanced = enhance_image_prompt(
                    prompt, model_id, settings["api_provider"], settings["api_key"], style=style
                )
            self._send_json(200, {"enhanced_prompt": enhanced})
            return

        if self.path == "/api/generate-image":
            data = self._read_json()
            prompt = (data.get("prompt") or "").strip()
            ref_image = data.get("ref_image")
            model_id = data.get("model_id", "nova-free")
            aspect_ratio = data.get("aspect_ratio", "1:1")
            if aspect_ratio not in ("1:1", "9:16", "16:9"):
                aspect_ratio = "1:1"
            style = data.get("style", "auto")
            if style not in IMAGE_STYLE_MAP:
                style = "auto"
            resolution = data.get("resolution", "standard")
            if resolution not in ("standard", "1080p"):
                resolution = "standard"

            if not prompt and not (isinstance(ref_image, dict) and ref_image.get("data")):
                self._send_json(400, {"error": "Rasm tavsifini yozing yoki rasm yuklang."})
                return

            with _db() as conn:
                user = user_by_token(conn, self._session_token())
                if user is None:
                    self._send_json(401, {"error": "Avval saytga nik bilan kiring."})
                    return

                if user["is_banned"] and not user["is_admin"]:
                    self._send_json(
                        403,
                        {
                            "banned": True,
                            "error": f"Siz Admin tomonidan bloklangansiz (BAN). Murojaat uchun Telegram: {ADMIN_TELEFON}.",
                        },
                    )
                    return

                if model_id not in MODELLAR:
                    self._send_json(400, {"error": "Noma'lum model tanlandi."})
                    return

                allowed = json.loads(user["allowed_models"])
                is_admin = bool(user["is_admin"])
                is_unlimited = bool(user["is_unlimited"])

                if not is_admin and model_id not in allowed:
                    self._send_json(
                        403,
                        {
                            "locked": True,
                            "error": (
                                f"{MODELLAR[model_id]['nomi']} pulli model va bloklangan. "
                                f"Ruxsat olish uchun Admindan so'rab oling (Telegram: {ADMIN_TELEFON})."
                            ),
                        },
                    )
                    return

                settings = get_settings(conn)
                hit_bad, bad_code, bad_msg = check_forbidden_words(conn, user, prompt, settings)
                if hit_bad:
                    self._send_json(bad_code, {"banned": bad_code == 403, "error": bad_msg})
                    return

                img_limit = int(settings["free_image_limit"])
                bonus_img = int(user["bonus_image"] or 0)
                if not is_admin and not is_unlimited and user["daily_image_used"] >= img_limit and bonus_img <= 0:
                    self._send_json(
                        429,
                        {
                            "limit_reached": True,
                            "error": (
                                f"Kunlik rasm limitingiz tugadi ({img_limit}/{img_limit}). "
                                f"Cheksiz ruxsat yoki promokod uchun Admindan so'rang (Telegram: {ADMIN_TELEFON})."
                            ),
                        },
                    )
                    return

                try:
                    gen_res = run_image_generation(
                        settings,
                        prompt,
                        model_id,
                        aspect_ratio=aspect_ratio,
                        style=style,
                        resolution=resolution,
                        ref_image=ref_image if isinstance(ref_image, dict) else None,
                    )
                except Exception as err:
                    self._send_json(400, {"error": str(err)})
                    return

                if not gen_res.get("ok"):
                    self._send_json(200, {"image_ready": False, "message": gen_res.get("message", "Rasm yaratib bo'lmadi.")})
                    return

                image_url = gen_res["image_url"]
                engine_used = gen_res["engine"]
                visual_prompt = gen_res["visual_prompt"]
                prompt = gen_res["prompt"]
                out_w = gen_res["width"]
                out_h = gen_res["height"]

                is_pub_flag = 1 if data.get("is_public") else 0
                now_ts = hozirgi_vaqt()
                cur = conn.execute(
                    """
                    INSERT INTO generated_images (user_id, prompt, translated_prompt, model_id, aspect_ratio, style, resolution, is_public, image_url, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user["id"], prompt, visual_prompt, model_id, aspect_ratio, style, resolution, is_pub_flag, image_url, now_ts),
                )
                new_img_id = int(cur.lastrowid or 0)
                # Har bir foydalanuvchi uchun oxirgi 24 ta rasmni saqlab qolamiz
                conn.execute(
                    """
                    DELETE FROM generated_images
                    WHERE user_id = ? AND id NOT IN (
                        SELECT id FROM generated_images WHERE user_id = ? ORDER BY id DESC LIMIT 24
                    )
                    """,
                    (user["id"], user["id"]),
                )

                if not is_admin and not is_unlimited:
                    if user["daily_image_used"] < img_limit:
                        conn.execute(
                            "UPDATE users SET daily_image_used = daily_image_used + 1 WHERE id = ?",
                            (user["id"],),
                        )
                    elif bonus_img > 0:
                        conn.execute(
                            "UPDATE users SET bonus_image = MAX(0, bonus_image - 1) WHERE id = ?",
                            (user["id"],),
                        )
                conn.commit()

                self._send_json(
                    200,
                    {
                        "image_ready": True,
                        "image_id": new_img_id,
                        "engine": engine_used,
                        "image_url": image_url,
                        "model_nomi": MODELLAR[model_id]["nomi"],
                        "translated_prompt": visual_prompt,
                        "aspect_ratio": aspect_ratio,
                        "style": style,
                        "resolution": resolution,
                        "width": out_w,
                        "height": out_h,
                    },
                )
            return

        if self.path == "/api/admin/update-user":
            data = self._read_json()
            with _db() as conn:
                caller = user_by_token(conn, self._session_token())
                if not caller or not caller["is_admin"]:
                    self._send_json(403, {"error": "Faqat admin ruxsat bera oladi."})
                    return

                target_id = int(data.get("user_id", 0))
                target = conn.execute(
                    "SELECT id, is_admin, is_unlimited, is_banned, vip_expires_at, allowed_models FROM users WHERE id = ?",
                    (target_id,),
                ).fetchone()
                if target is None:
                    self._send_json(404, {"error": "Foydalanuvchi topilmadi."})
                    return

                is_banned = (1 if data["is_banned"] else 0) if "is_banned" in data else target["is_banned"]
                if target["is_admin"] and is_banned:
                    self._send_json(400, {"error": "Adminni ban qilib bo'lmaydi."})
                    return

                is_unlimited = (
                    (1 if data["is_unlimited"] else 0)
                    if "is_unlimited" in data
                    else target["is_unlimited"]
                )
                if "allowed_models" in data:
                    allowed_models = data.get("allowed_models") or ["nova-free"]
                    if "nova-free" not in allowed_models:
                        allowed_models.insert(0, "nova-free")
                    filtered = [m for m in allowed_models if m in MODELLAR]
                else:
                    filtered = json.loads(target["allowed_models"])

                vip_expires_at = target["vip_expires_at"]
                if "vip_days" in data:
                    days = int(data["vip_days"])
                    if days > 0:
                        vip_expires_at = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
                    elif days <= 0:
                        vip_expires_at = ""

                conn.execute(
                    "UPDATE users SET is_unlimited = ?, is_banned = ?, vip_expires_at = ?, allowed_models = ? WHERE id = ?",
                    (is_unlimited, is_banned, vip_expires_at, json.dumps(filtered), target_id),
                )
                conn.commit()
            self._send_json(200, {"ok": True, "vip_expires_at": vip_expires_at})
            return

        if self.path == "/api/admin/promo":
            data = self._read_json()
            action = data.get("action", "create")

            def _resolve_expiry(payload: dict) -> str:
                raw_dt = str(payload.get("expires_at") or "").strip()
                if raw_dt:
                    norm = raw_dt.replace("T", " ")[:16]
                    try:
                        datetime.strptime(norm, "%Y-%m-%d %H:%M")
                        return norm
                    except ValueError:
                        pass
                vh = int(payload.get("valid_hours") or 0)
                if vh > 0:
                    return (datetime.now() + timedelta(hours=vh)).strftime("%Y-%m-%d %H:%M")
                return ""

            with _db() as conn:
                caller = user_by_token(conn, self._session_token())
                if not caller or not caller["is_admin"]:
                    self._send_json(403, {"error": "Faqat admin promokod boshqara oladi."})
                    return

                if action == "create":
                    code = (data.get("code") or "").strip().upper()[:24]
                    if not code:
                        code = f"NOVA{secrets.token_hex(2).upper()}"
                    vip_days = max(0, int(data.get("vip_days", 0)))
                    vip_hours = max(0, int(data.get("vip_hours", 0)))
                    grant_unlimited = 1 if data.get("grant_unlimited") else 0
                    raw_models = data.get("allowed_models") or ["nova-free"]
                    if "nova-free" not in raw_models:
                        raw_models.insert(0, "nova-free")
                    allowed_models = [m for m in raw_models if m in MODELLAR]
                    bonus_text = max(0, int(data.get("bonus_text", 0)))
                    bonus_image = max(0, int(data.get("bonus_image", 0)))
                    max_uses = max(1, int(data.get("max_uses", 5)))
                    expires_at = _resolve_expiry(data)
                    is_approved = 1 if data.get("approve_now") else 0
                    try:
                        conn.execute(
                            """
                            INSERT INTO promo_codes (code, vip_days, vip_hours, grant_unlimited, allowed_models, bonus_text, bonus_image, max_uses, is_active, is_approved, expires_at, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                            """,
                            (
                                code,
                                vip_days,
                                vip_hours,
                                grant_unlimited,
                                json.dumps(allowed_models),
                                bonus_text,
                                bonus_image,
                                max_uses,
                                is_approved,
                                expires_at,
                                hozirgi_vaqt(),
                            ),
                        )
                        conn.commit()
                    except sqlite3.IntegrityError:
                        self._send_json(400, {"error": f"'{code}' promokodi allaqachon mavjud."})
                        return
                    self._send_json(
                        200,
                        {"ok": True, "code": code, "is_approved": bool(is_approved), "expires_at": expires_at},
                    )
                    return

                promo_id = int(data.get("promo_id", 0))
                if action == "approve":
                    conn.execute("UPDATE promo_codes SET is_approved = 1, is_active = 1 WHERE id = ?", (promo_id,))
                    conn.commit()
                elif action == "unapprove":
                    conn.execute("UPDATE promo_codes SET is_approved = 0 WHERE id = ?", (promo_id,))
                    conn.commit()
                elif action == "update_time":
                    new_exp = _resolve_expiry(data)
                    conn.execute("UPDATE promo_codes SET expires_at = ? WHERE id = ?", (new_exp, promo_id))
                    conn.commit()
                elif action == "toggle":
                    row = conn.execute("SELECT is_active FROM promo_codes WHERE id = ?", (promo_id,)).fetchone()
                    if row:
                        conn.execute("UPDATE promo_codes SET is_active = ? WHERE id = ?", (0 if row["is_active"] else 1, promo_id))
                        conn.commit()
                elif action == "delete":
                    conn.execute("DELETE FROM promo_redemptions WHERE promo_id = ?", (promo_id,))
                    conn.execute("DELETE FROM promo_codes WHERE id = ?", (promo_id,))
                    conn.commit()
            self._send_json(200, {"ok": True})
            return

        if self.path == "/api/admin/settings":
            data = self._read_json()
            with _db() as conn:
                caller = user_by_token(conn, self._session_token())
                if not caller or not caller["is_admin"]:
                    self._send_json(403, {"error": "Faqat admin sozlay oladi."})
                    return

                provider = data.get("api_provider", "none")
                if provider not in ("none", "gemini", "openai"):
                    provider = "none"

                key_val = (data.get("api_key") or "").strip()
                if key_val:
                    if provider == "none":
                        detected = detect_provider_from_key(key_val)
                        if detected:
                            provider = detected
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('api_key', ?)",
                        (key_val,),
                    )
                else:
                    existing_key = conn.execute(
                        "SELECT value FROM settings WHERE key = 'api_key'"
                    ).fetchone()
                    has_existing = bool(existing_key and existing_key["value"])
                    if provider == "none" and not has_existing:
                        conn.execute(
                            "INSERT OR REPLACE INTO settings (key, value) VALUES ('api_key', '')"
                        )

                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES ('api_provider', ?)",
                    (provider,),
                )

                hf_val = (data.get("hf_token") or "").strip()
                if hf_val:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('hf_token', ?)",
                        (hf_val,),
                    )
                elif data.get("clear_hf"):
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('hf_token', '')")

                if "free_text_limit" in data:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('free_text_limit', ?)",
                        (str(max(1, int(data["free_text_limit"]))),),
                    )
                if "free_image_limit" in data:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('free_image_limit', ?)",
                        (str(max(0, int(data["free_image_limit"]))),),
                    )
                if "public_url" in data:
                    pub = (data.get("public_url") or "").strip().rstrip("/")
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('public_url', ?)",
                        (pub,),
                    )
                if "site_banner" in data:
                    banner_txt = str(data.get("site_banner") or "").strip()[:300]
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('site_banner', ?)",
                        (banner_txt,),
                    )
                if "banned_words" in data:
                    bw_txt = str(data.get("banned_words") or "").strip()[:1000]
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('banned_words', ?)",
                        (bw_txt,),
                    )
                if "google_client_id" in data:
                    gcid = str(data.get("google_client_id") or "").strip()[:300]
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('google_client_id', ?)",
                        (gcid,),
                    )
                conn.commit()
                updated = get_settings(conn)
            self._send_json(
                200,
                {
                    "ok": True,
                    "api_provider": updated["api_provider"],
                    "hf_configured": bool(updated.get("hf_token")),
                    "api_configured": bool(
                        updated["api_provider"] != "none" and updated["api_key"]
                    ),
                },
            )
            return

        if self.path == "/api/admin/broadcast-gift":
            data = self._read_json()
            with _db() as conn:
                caller = user_by_token(conn, self._session_token())
                if not caller or not caller["is_admin"]:
                    self._send_json(403, {"error": "Faqat admin sovg'a tarqata oladi."})
                    return
                b_text = max(0, int(data.get("bonus_text", 0)))
                b_img = max(0, int(data.get("bonus_image", 0)))
                vip_days = max(0, int(data.get("vip_days", 0)))
                banner = (data.get("banner") or "").strip()[:300]
                if b_text == 0 and b_img == 0 and vip_days == 0:
                    self._send_json(400, {"error": "Kamida bitta sovg'a qiymatini kiriting."})
                    return
                if b_text > 0 or b_img > 0:
                    conn.execute(
                        "UPDATE users SET bonus_text = bonus_text + ?, bonus_image = bonus_image + ? WHERE is_banned = 0",
                        (b_text, b_img),
                    )
                if vip_days > 0:
                    exp = (datetime.now() + timedelta(days=vip_days)).strftime("%Y-%m-%d %H:%M")
                    conn.execute(
                        """
                        UPDATE users
                        SET is_unlimited = 1, vip_expires_at = ?, allowed_models = '["nova-free","nova-st-5.2"]'
                        WHERE is_banned = 0 AND is_admin = 0
                        """,
                        (exp,),
                    )
                if banner:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('site_banner', ?)",
                        (banner,),
                    )
                affected = conn.execute("SELECT COUNT(*) FROM users WHERE is_banned = 0").fetchone()[0]
                conn.commit()
            self._send_json(200, {"ok": True, "affected_users": int(affected)})
            return

        self._send_json(404, {"error": "Yo'l topilmadi"})

    def log_message(self, format: str, *args) -> None:
        return


ACTIVE_PORT = 8000


def get_lan_ip() -> str:
    """Kompyuterning Wi-Fi / lokal tarmoqdagi IP manzilini aniqlaydi."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def start_cloudflared_tunnel(port: int) -> subprocess.Popen | None:
    """Agar cloudflared mavjud bo'lsa, telefon va internetdan kirish uchun tezkor HTTPS tunnel ochadi."""
    local_cf = LOYIHA_PAPKA / ".venv" / "Scripts" / "cloudflared.exe"
    cf_bin = str(local_cf) if local_cf.exists() else shutil.which("cloudflared")
    if not cf_bin:
        return None

    proc = subprocess.Popen(
        [cf_bin, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )

    def _watch() -> None:
        assert proc.stdout is not None
        saved_url = ""
        for line in proc.stdout:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and m.group(0) != saved_url:
                saved_url = m.group(0)
                with _db() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('public_url', ?)",
                        (saved_url,),
                    )
                    conn.commit()
                print(f"Internet silka (telefonga tashlash uchun): {saved_url}", flush=True)

    threading.Thread(target=_watch, daemon=True).start()
    return proc


def run_server(port: int | None = None, open_browser: bool | None = None) -> None:
    """Ma'lumotlar bazasini tayyorlaydi va serverni mahalliy yoki bulut muhitida ishga tushiradi."""
    global ACTIVE_PORT
    init_db()
    env_port = os.environ.get("PORT")
    is_cloud = bool(env_port) or ("--public" in sys.argv)
    use_tunnel = ("--tunnel" in sys.argv) and not env_port
    bind_host = "0.0.0.0"
    final_port = int(env_port) if env_port else (port or 8000)
    ACTIVE_PORT = final_port
    should_open = (not is_cloud and "--no-browser" not in sys.argv) if open_browser is None else open_browser

    if not is_cloud:
        with _db() as conn:
            cur_pub = conn.execute("SELECT value FROM settings WHERE key = 'public_url'").fetchone()
            if cur_pub and "trycloudflare.com" in cur_pub["value"]:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('public_url', '')")
                conn.commit()

    url = f"http://127.0.0.1:{final_port}"
    try:
        server = ThreadingHTTPServer((bind_host, final_port), AIRequestHandler)
    except OSError:
        print(f"Server allaqachon ishlamoqda: {url}")
        if should_open:
            webbrowser.open(url)
        return

    tunnel_proc = start_cloudflared_tunnel(final_port) if use_tunnel else None
    print(f"NOVASTRIKE AI Studio ishga tushdi: {url} (Wi-Fi: http://{get_lan_ip()}:{final_port})", flush=True)
    if should_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer to'xtatildi.")
    finally:
        server.server_close()
        if tunnel_proc is not None:
            tunnel_proc.terminate()


if __name__ == "__main__":
    run_server()
