import streamlit as st
import os
import re
import requests
import serpapi
from urllib.parse import urlparse, unquote, parse_qs, urlencode, urlunparse, quote_plus
from datetime import datetime
from dotenv import load_dotenv
import asyncio
import threading
import importlib
import json
import html

try:
    import altair as alt
    import pandas as pd
    ALT_AVAILABLE = True
except Exception:
    ALT_AVAILABLE = False

# =====================================================
# MCP SDK IMPORTS (compatible with newer SDK versions)
# =====================================================
MCP_IMPORT_ERROR = ""
MCP_SDK_AVAILABLE = False
ClientSession = None
_mcp_transport = None

try:
    from mcp import ClientSession  # type: ignore
    # Newer SDKs expose `streamable_http_client`; older ones `streamablehttp_client`.
    for _module_name, _func_name in (
        ("mcp.client.streamable_http", "streamable_http_client"),
        ("mcp.client.streamable_http", "streamablehttp_client"),
    ):
        try:
            _module = importlib.import_module(_module_name)
            _candidate = getattr(_module, _func_name, None)
            if _candidate is not None:
                _mcp_transport = _candidate
                break
        except Exception as _exc:  # keep trying other names
            MCP_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"
    MCP_SDK_AVAILABLE = _mcp_transport is not None
    if not MCP_SDK_AVAILABLE and not MCP_IMPORT_ERROR:
        MCP_IMPORT_ERROR = "Streamable HTTP client function not found in installed MCP SDK."
except Exception as _exc:
    MCP_SDK_AVAILABLE = False
    MCP_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"

# =====================================================
# BHARAT PRICE COMPARE - PriceInIndia MCP retailer integration
# =====================================================
st.set_page_config(page_title="Bharat Price Compare", page_icon="🛒", layout="wide", initial_sidebar_state="collapsed")
load_dotenv()

# API configuration: Streamlit Secrets first, then .env/environment.
def secret_or_env(name, default=""):
    try:
        value = st.secrets.get(name, default)
    except Exception:
        value = default
    return str(value or os.getenv(name, default) or "").strip()

SERPAPI_API_KEY = secret_or_env("SERPAPI_API_KEY")
AMAZON_ASSOCIATE_TAG = secret_or_env("AMAZON_ASSOCIATE_TAG")
APISH_KEY = secret_or_env("APISH_KEY")
CROMA_API_URL = "https://api.api.sh/croma/v1/search"
PRICEININDIA_MCP_URL = "https://mcp.priceinindia.website/mcp"
# Retailers fetched through the PriceInIndia MCP server (Croma uses its own direct API).
SUPPORTED_STORES = {
    "Amazon India": "amazon.in",
    "Flipkart": "flipkart.com",
    "Reliance Digital": "reliancedigital.in",
}
RETAILER_ALIASES = {
    "Amazon India": ("amazon.in", "amazon"),
    "Flipkart": ("flipkart.com", "flipkart"),
    "Reliance Digital": ("reliancedigital.in", "reliancedigital", "reliance digital"),
}
ALL_RETAILER_LABELS = ["Amazon India", "Flipkart", "Reliance Digital", "Croma"]

# =====================================================
# CUSTOM CSS
# =====================================================
st.markdown("""\
<style>
@import url('https://fonts.googleapis.com/css2?family=Nunito:wght@400;600;700;800&display=swap');
:root { --navy:#0b1f4d; --saffron:#ff7a1a; --green:#138808; --ink:#1c2540; --mut:#6b7390; --line:#e8eaf2; }
html, body, .stApp, .stApp p, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp button { font-family:'Nunito','Segoe UI',sans-serif; }
.stApp { background:#f5f6fa; color:var(--ink); }
header[data-testid="stHeader"] { background:transparent; }
header[data-testid="stHeader"] * { color:var(--ink) !important; }
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"] { display:none !important; }
.block-container { padding-top:1.2rem; padding-bottom:3rem; max-width:1400px; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4 { color:var(--navy) !important; font-weight:800; }
.stApp p, .stApp label, .stApp li { color:var(--ink); }
.stApp [data-testid="stCaptionContainer"] * { color:var(--mut) !important; }
.stApp hr { border-color:var(--line); }

/* Top bar + tricolor line */
.topbar { display:flex; align-items:center; justify-content:space-between; background:#fff; border:1px solid var(--line); border-radius:14px; padding:12px 20px; margin-bottom:6px; box-shadow:0 2px 10px rgba(11,31,77,.04); }
.brand-name { font-size:24px; font-weight:800; color:var(--navy); }
.brand-name b { color:var(--saffron); }
.top-tag { color:var(--mut); font-size:13px; font-weight:600; }
.tricolor { height:5px; border-radius:5px; background:linear-gradient(90deg,#ff7a1a 0 33%,#ffffff 33% 66%,#138808 66% 100%); border:1px solid var(--line); margin-bottom:14px; }

/* Pill-style radios (navigation, sort, store filter) */
[data-testid="stRadio"] [role="radiogroup"] { gap:8px; flex-wrap:wrap; }
[data-testid="stRadio"] label { background:#fff; border:1px solid var(--line); border-radius:999px; padding:6px 16px; cursor:pointer; }
[data-testid="stRadio"] label > div:first-child { display:none; }
[data-testid="stRadio"] label:has(input:checked) { background:var(--navy); border-color:var(--navy); }
[data-testid="stRadio"] label:has(input:checked) * { color:#fff !important; }

/* Hero */
.hero2 { text-align:center; background:linear-gradient(135deg,#fff3e6,#ffffff 55%,#e9f7e7); border:1px solid var(--line); border-radius:18px; padding:38px 20px 30px; margin:8px 0 16px; }
.hero2-tag { color:var(--saffron); font-size:13px; font-weight:800; letter-spacing:3px; }
.hero2-title { font-size:42px; font-weight:800; line-height:1.2; margin-top:10px; color:var(--navy) !important; }
.hero2-title span { color:var(--saffron); }
.hero2 p { color:var(--mut) !important; font-size:16px; margin:10px 0 0; }
.store-strip { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin:10px 0 4px; }
.store-strip span { color:var(--mut); font-weight:700; font-size:13px; }
.store-strip b { background:#fff; border:1px solid var(--line); border-radius:999px; padding:5px 14px; font-size:13px; color:var(--navy); }
.chiplabel { font-weight:800; color:var(--navy); margin:12px 0 4px; }
.how { display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin:8px 0 6px; }
.how div { background:#fff; border:1px solid var(--line); border-radius:14px; padding:18px; color:var(--mut); font-size:14px; }
.how b { display:block; color:var(--navy); font-size:16px; margin-bottom:4px; }

/* Inputs, forms */
div[data-testid="stTextInput"] input { height:52px; background:#fff; color:var(--ink); border:2px solid var(--navy); border-radius:12px; font-size:16px; }
div[data-testid="stTextInput"] input::placeholder { color:#a3a9bf; }
[data-testid="stForm"] { background:#fff; border:1px solid var(--line); border-radius:14px; }
[data-testid="stExpander"] details { background:#fff; border:1px solid var(--line); border-radius:10px; }
[data-testid="stAlert"] * { color:#343a40 !important; }

/* Buttons: secondary = outline, primary = saffron */
div.stButton > button, [data-testid="stFormSubmitButton"] button { background:#fff; border:1.5px solid var(--navy); border-radius:10px; font-weight:800; min-height:46px; }
div.stButton > button *, [data-testid="stFormSubmitButton"] button * { color:var(--navy) !important; }
div.stButton > button:hover, [data-testid="stFormSubmitButton"] button:hover { background:#eef1fb; }
button[kind="primary"], button[kind="primaryFormSubmit"], button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primaryFormSubmit"] { background:var(--saffron) !important; border-color:var(--saffron) !important; }
button[kind="primary"] *, button[kind="primaryFormSubmit"] *, button[data-testid="stBaseButton-primary"] *, button[data-testid="stBaseButton-primaryFormSubmit"] * { color:#fff !important; }
.stApp a[data-testid^="stBaseLinkButton"] { background:var(--saffron); border:none; border-radius:10px; font-weight:800; }
.stApp a[data-testid^="stBaseLinkButton"]:hover { background:#e56a10; }
.stApp a[data-testid^="stBaseLinkButton"] * { color:#fff !important; }
a.pc-view { display:block; text-align:center; border:1.5px solid var(--navy); color:var(--navy) !important; border-radius:10px; padding:9px; font-weight:800; text-decoration:none; font-size:14px; margin-top:4px; }
a.pc-view:hover { background:#eef1fb; }

/* Stat tiles, store chips */
.tiles { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:10px 0; }
.tile { background:#fff; border:1px solid var(--line); border-top:4px solid var(--saffron); border-radius:12px; padding:14px 16px; }
.tile.g { border-top-color:var(--green); }
.tile small { display:block; color:var(--mut); font-weight:700; font-size:12px; }
.tile b { display:block; color:var(--navy); font-size:26px; font-weight:800; line-height:1.3; }
.tile em { color:var(--mut); font-size:12px; font-style:normal; }
.bs-row { display:flex; gap:10px; flex-wrap:wrap; margin:6px 0 10px; }
.bs { background:#fff; border:1px solid var(--line); border-radius:999px; padding:8px 16px; font-weight:700; color:var(--ink); font-size:14px; }
.bs.best { background:#ffd84d; border-color:#f2b705; color:#3d2f00; }
.st-row { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin:6px 0 8px; }
.st-chip { background:#fff; border:1px solid var(--line); border-radius:12px; padding:10px 14px; display:flex; flex-direction:column; gap:2px; font-size:13px; color:var(--mut); }
.st-chip b { color:var(--navy); font-size:15px; }
.st-chip.ok { background:#ffd84d; border-color:#f2b705; color:#3d2f00; }
.st-chip.err { background:#fde8e8; border-color:#f5b5b5; }

/* Product cards (grid) */
.pcard-marker { display:none; }
[data-testid="stVerticalBlockBorderWrapper"]:has(.pcard-marker) { background:#fff; border:1px solid var(--line) !important; border-radius:14px; box-shadow:0 2px 12px rgba(11,31,77,.06); }
.pc-img { position:relative; height:190px; display:flex; align-items:center; justify-content:center; padding:10px; }
.pc-img img { max-height:170px; max-width:100%; object-fit:contain; }
.pc-noimg { font-size:46px; }
.pc-ribbon { position:absolute; top:6px; left:6px; background:var(--green); color:#fff; font-size:12px; font-weight:800; padding:4px 10px; border-radius:6px; }
.pc-store { display:inline-block; background:#eef1fb; color:var(--navy); font-weight:800; font-size:12px; padding:3px 10px; border-radius:999px; }
.pc-band { display:inline-block; font-weight:800; font-size:11px; padding:3px 9px; border-radius:999px; margin-left:6px; }
.pc-band.g { background:#e1f5df; color:#0d6b05; } .pc-band.f { background:#fff1c9; color:#8a6100; } .pc-band.p { background:#fde8e8; color:#b42339; }
.pc-title { font-size:14px; font-weight:700; line-height:1.35; height:38px; overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; margin:8px 0 4px; color:var(--ink); }
.pc-price { font-size:26px; font-weight:800; color:var(--navy); line-height:1.2; }
.pc-mrp { text-decoration:line-through; color:#8a91a8; font-size:13px; margin-right:6px; }
.pc-off { color:var(--green); font-weight:800; font-size:13px; }
.pc-diff { color:#b42339; font-size:12px; font-weight:700; }
.pc-meta { color:var(--mut); font-size:12px; margin:2px 0 6px; }

/* Cards / yellow boxes / footer */
.feature-card { background:#fff; border:1px solid var(--line); border-radius:14px; padding:20px; min-height:140px; margin-bottom:12px; border-top:4px solid var(--saffron); }
.feature-title { color:var(--navy); font-size:17px; font-weight:800; margin-top:10px; }
.feature-description { color:var(--mut); font-size:13px; margin-top:7px; line-height:1.5; }
.platform-card { background:#fff; border:1px solid var(--line); padding:15px 10px; border-radius:12px; text-align:center; color:var(--navy); font-weight:800; margin-bottom:10px; }
.platform-status { font-size:11px; color:var(--green); margin-top:5px; font-weight:600; }
.deal-card { background:#fff; border:1px solid var(--line); padding:15px; border-radius:12px; margin-bottom:10px; }
.ybox { background:#ffd84d; border:1px solid #f2b705; border-left:5px solid #f8b425; border-radius:8px; padding:12px 16px; margin:6px 0 10px 0; color:#3d2f00 !important; font-weight:700; font-size:14px; line-height:1.4; }
.ybox * { color:#3d2f00 !important; }
.footer { border-top:1px solid var(--line); padding-top:20px; margin-top:50px; text-align:center; color:var(--mut); font-size:12px; }
@media (max-width:900px) { .tiles, .st-row { grid-template-columns:repeat(2,1fr); } .how { grid-template-columns:1fr; } .hero2-title { font-size:30px; } }
</style>
""", unsafe_allow_html=True)

# Yellow highlight box (used instead of green success boxes)
def success_box(message):
    st.markdown(f"<div class='ybox'>{html.escape(str(message))}</div>", unsafe_allow_html=True)

# =====================================================
# SESSION STATE
# =====================================================
for key, initial in {
    "product_url": "", "search_history": [], "live_results": [], "last_query": "",
    "custom_affiliate_url": "", "croma_results": [], "croma_error": "", "croma_query": "",
    "url_comparison_results": [], "url_comparison_query": "",
    "mcp_results": [], "mcp_query": "", "mcp_error": "", "retailer_status": {}
}.items():
    if key not in st.session_state:
        st.session_state[key] = initial

# =====================================================
# SUPPORTED PLATFORMS / URL ANALYZER
# =====================================================
PLATFORMS = {
    "flipkart.com": "Flipkart", "amazon.in": "Amazon India",
    "reliancedigital.in": "Reliance Digital", "croma.com": "Croma"
}

def analyze_product_url(url):
    url = (url or "").strip()
    if not url:
        return None, "Please enter a product URL."
    if not url.startswith(("https://", "http://")):
        url = "https://" + url
    try:
        parsed = urlparse(url)
        domain = (parsed.hostname or "").lower().removeprefix("www.")
        platform = next((name for website, name in PLATFORMS.items() if domain == website or domain.endswith("." + website)), None)
        if not platform:
            return None, "This shopping platform is not supported yet."
        return {"url": url, "platform": platform, "domain": domain}, None
    except Exception:
        return None, "Invalid product URL."


def extract_product_details_from_url(url):
    parsed = urlparse(url)
    domain = (parsed.hostname or "").lower().removeprefix("www.")
    path = unquote(parsed.path)
    asin = ""
    title = ""
    if "amazon.in" in domain:
        match = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", path, re.I)
        if match:
            asin = match.group(1).upper()
        if "/dp/" in path:
            title_path = path.split("/dp/")[0]
        elif "/gp/product/" in path:
            title_path = path.split("/gp/product/")[0]
        else:
            title_path = path
        title = re.sub(r"^/", "", title_path)
    else:
        # Flipkart / Croma style: /product-name/p/<id>   Reliance style: /product/name/<id>
        path = re.sub(r"/p/[A-Za-z0-9]+/?$", "", path)
        path = re.sub(r"/\d{6,}/?$", "", path)
        title = path
    title = re.sub(r"[-_/]+", " ", title)
    title = re.sub(r"\b(?:dp|gp|product|products|item|ref|tag)\b", " ", title, flags=re.I)
    title = re.sub(r"\s+", " ", title).strip()[:180]
    return {"title": title, "asin": asin, "domain": domain}


def product_query_from_url(url):
    return extract_product_details_from_url(url).get("title", "")


_STOPWORDS = {"for","with","and","the","of","in","on","by","from","to","new","best","buy","online","india","amazon","flipkart","croma","reliance","digital","product","men","women","unisex","pack","pcs","piece","pieces"}

def _title_tokens(text):
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {word for word in words if len(word) > 1 and word not in _STOPWORDS}

def product_title_match_score(anchor_title, candidate_title):
    a, b = _title_tokens(anchor_title), _title_tokens(candidate_title)
    if not a or not b:
        return 0.0
    overlap = len(a & b)
    recall, precision = overlap / len(a), overlap / len(b)
    score = 0.72 * recall + 0.28 * precision
    if a.issubset(b):
        score = max(score, 0.82)
    return min(score, 1.0)

def filter_comparison_matches(anchor_title, results, minimum_score=0.48):
    kept = []
    for product in results or []:
        product["match_score"] = product_title_match_score(anchor_title, product.get("title", ""))
        if product["match_score"] >= minimum_score:
            kept.append(product)
    return kept

# =====================================================
# PRICE HELPERS + AFFILIATE LINKS
# =====================================================
def parse_price(price_text):
    if price_text is None:
        return None
    if isinstance(price_text, bool):
        return None
    if isinstance(price_text, (int, float)):
        return float(price_text)
    if isinstance(price_text, dict):
        for k in ("value", "amount", "price", "selling_price"):
            if k in price_text:
                return parse_price(price_text[k])
        return None
    text = str(price_text).replace(",", "")
    match = re.search(r"\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except (ValueError, TypeError):
        return None

def convert_to_affiliate_link(original_url):
    if not original_url:
        return original_url, False, "No URL"
    if not AMAZON_ASSOCIATE_TAG:
        return original_url, False, "Affiliate tag not configured"
    try:
        parsed = urlparse(original_url)
        domain = (parsed.hostname or "").lower().removeprefix("www.")
        if not (domain == "amazon.in" or domain.endswith(".amazon.in")):
            return original_url, False, "Standard Link"
        params = parse_qs(parsed.query, keep_blank_values=True)
        params["tag"] = [AMAZON_ASSOCIATE_TAG]
        return urlunparse(parsed._replace(query=urlencode(params, doseq=True))), True, "Amazon Affiliate"
    except Exception:
        return original_url, False, "Standard Link"

def _sort_by_price(products):
    products.sort(key=lambda p: p.get("price") if p.get("price") is not None else float("inf"))
    return products

def _dedupe_products(products):
    unique, seen = [], set()
    for item in products:
        title_key = re.sub(r"\s+", " ", str(item.get("title", "")).strip().lower())
        link_key = str(item.get("link", "")).strip().lower().split("?")[0].rstrip("/")
        keys = {("l", item.get("source", "").lower(), link_key)} if link_key else set()
        keys.add(("t", item.get("source", "").lower(), title_key, item.get("price")))
        if any(k in seen for k in keys):
            continue
        seen.update(keys)
        unique.append(item)
    return unique

# =====================================================
# PRICEININDIA MCP - AMAZON / FLIPKART / RELIANCE DIGITAL
# =====================================================
def _run_async(coro_factory):
    """Run an async job safely from Streamlit (works even if an event loop is already running)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())
    box = {}
    def worker():
        try:
            box["value"] = asyncio.run(coro_factory())
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _mcp_payload_to_products(result):
    """Extract product records from MCP structured/text result payloads."""
    payloads = []
    structured = getattr(result, "structuredContent", None) or getattr(result, "structured_content", None)
    if structured is not None:
        payloads.append(structured)
    for content in getattr(result, "content", []) or []:
        text_value = getattr(content, "text", None)
        if text_value:
            try:
                payloads.append(json.loads(text_value))
            except (ValueError, TypeError):
                pass
    found = []
    def walk(obj):
        if isinstance(obj, list):
            for item in obj:
                walk(item)
        elif isinstance(obj, dict):
            if any(k in obj for k in ("title", "name", "product_name")) and any(k in obj for k in ("price", "selling_price", "sale_price", "extracted_price", "url", "link", "product_url", "product_link")):
                found.append(obj)
            else:
                for value in obj.values():
                    walk(value)
        elif isinstance(obj, str):
            # Some servers return JSON encoded as a string inside a field.
            stripped = obj.strip()
            if stripped[:1] in "[{":
                try:
                    walk(json.loads(stripped))
                except (ValueError, TypeError):
                    pass
    for payload in payloads:
        walk(payload)
    deduped, seen = [], set()
    for item in found:
        title = str(item.get("title") or item.get("name") or item.get("product_name") or "").strip()
        link = str(item.get("link") or item.get("url") or item.get("product_url") or item.get("product_link") or "").strip()
        key = (title.lower(), link.lower())
        if title and key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def _clean_image(image):
    if isinstance(image, list):
        image = image[0] if image else ""
    if isinstance(image, dict):
        image = image.get("url") or image.get("src") or image.get("link") or ""
    image = str(image or "").strip()
    if image.startswith("//"):
        image = "https:" + image
    return image if image.startswith(("https://", "http://")) else ""


def _clean_link(link, domain=""):
    link = str(link or "").strip()
    if not link:
        return ""
    if link.startswith("//"):
        return "https:" + link
    if link.startswith(("https://", "http://")):
        return link
    if link.startswith("/") and domain:
        return f"https://www.{domain}{link}"
    if link.startswith("www."):
        return "https://" + link
    return link


_IMAGE_EXT = re.compile(r"\.(?:jpe?g|png|webp|gif|avif)(?:\?|$)", re.I)

def _collect_urls(obj, key_path="", out=None, depth=0):
    """Collect (key_path, url) pairs from any nesting level of a record."""
    if out is None:
        out = []
    if depth > 4:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            _collect_urls(v, f"{key_path}.{k}".lower(), out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:10]:
            _collect_urls(v, key_path, out, depth + 1)
    elif isinstance(obj, str):
        s = obj.strip()
        if s.startswith(("http://", "https://", "//")):
            out.append((key_path, s))
        elif s.startswith("/") and any(t in key_path for t in ("url", "link", "href", "image", "img", "thumb")):
            out.append((key_path, s))
    return out

def _is_image_entry(path, url):
    return any(t in path for t in ("image", "img", "thumb", "photo", "picture")) or bool(_IMAGE_EXT.search(url))

def _find_link_and_image(item, domain=""):
    entries = _collect_urls(item)
    link, image = "", ""
    # Explicit, well-known keys first
    for k in ("link", "url", "product_url", "product_link", "productUrl", "buy_url", "buy_link",
              "store_url", "store_link", "deeplink", "deep_link", "affiliate_url", "affiliate_link", "href", "pdp_url", "pdpUrl"):
        v = item.get(k)
        if isinstance(v, str) and v.strip():
            link = _clean_link(v, domain)
            break
    if not link:
        non_image = [(p, u) for p, u in entries if not _is_image_entry(p, u)]
        preferred = [(p, u) for p, u in non_image if any(t in p for t in ("url", "link", "href", "deeplink", "buy"))]
        pick = (preferred or non_image or [("", "")])[0][1]
        link = _clean_link(pick, domain)
    for k in ("image", "image_url", "imageUrl", "thumbnail", "thumb", "img", "images", "photo", "picture", "main_image"):
        v = _clean_image(item.get(k))
        if v:
            image = v
            break
    if not image:
        imgs = [u for p, u in entries if _is_image_entry(p, u)]
        if imgs:
            image = _clean_image(_clean_link(imgs[0], domain))
    return link, image


def _normalize_mcp_product(item, retailer_label, domain=""):
    title = str(item.get("title") or item.get("name") or item.get("product_name") or "Product")
    price_raw = item.get("price", item.get("selling_price", item.get("sale_price", item.get("extracted_price"))))
    price = parse_price(price_raw)
    link, image = _find_link_and_image(item, domain)
    product_id = str(item.get("product_id") or item.get("asin") or item.get("id") or "")
    # Genuine Amazon India product page from an ASIN when the server gives no link.
    if not link and retailer_label == "Amazon India":
        asin_value = str(item.get("asin") or product_id).strip().upper()
        if re.fullmatch(r"[A-Z0-9]{10}", asin_value):
            link = f"https://www.amazon.in/dp/{asin_value}"
    mrp = parse_price(item.get("mrp") or item.get("original_price") or item.get("list_price"))
    discount = item.get("discount") or item.get("discount_percent") or item.get("discount_text") or ""
    if isinstance(discount, (int, float)):
        discount = f"{discount:g}%"
    if not discount and price is not None and mrp and mrp > price:
        discount = f"{round((mrp - price) / mrp * 100)}% off"
    affiliate_link, is_affiliate, affiliate_type = convert_to_affiliate_link(link)
    evidence = " ".join(str(item.get(k) or "") for k in ("store", "retailer", "seller", "source", "domain", "platform", "merchant"))
    try:
        raw_sample = json.dumps(item, default=str, ensure_ascii=False)[:700]
    except Exception:
        raw_sample = str(item)[:700]
    return {
        "title": title, "price": price,
        "price_text": f"₹{price:,.0f}" if price is not None else str(price_raw or ""),
        "mrp": mrp, "discount": discount, "source": retailer_label,
        "retailer_evidence": evidence, "link": link,
        "affiliate_link": affiliate_link, "is_affiliate": is_affiliate, "affiliate_type": affiliate_type,
        "thumbnail": image, "rating": item.get("rating"),
        "reviews": item.get("reviews") or item.get("review_count"),
        "delivery": item.get("delivery") or "", "brand": item.get("brand") or "",
        "product_id": product_id,
        "highlights": item.get("highlights") or [], "raw_sample": raw_sample,
    }


def _belongs_to_retailer(item, label, domain):
    """Strict retailer check so a product is never shown under the wrong store."""
    aliases = RETAILER_ALIASES.get(label, (domain,))
    host = (urlparse(item.get("link", "")).hostname or "").lower().removeprefix("www.")
    evidence = (item.get("retailer_evidence") or "").lower()
    evidence_ok = any(alias in evidence for alias in aliases) if evidence else False
    if host:
        if host == domain or host.endswith("." + domain):
            return True
        # Redirect/tracking links from the MCP provider itself: trust only if the record names this retailer.
        if host.endswith("priceinindia.website"):
            return evidence_ok
        return False
    return evidence_ok


def _tool_input_properties(tool):
    schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            return props
    return {}


def _build_search_arguments(props, query, store_domain, label, with_store=True):
    """Build tool arguments that match the server's real input schema."""
    if props:
        args = {}
        for q_key in ("query", "q", "search", "keyword", "product_name", "name"):
            if q_key in props:
                args[q_key] = query
                break
        else:
            args["query"] = query
        if with_store and "store" in props:
            enum = props["store"].get("enum") if isinstance(props["store"], dict) else None
            value = store_domain
            if enum:
                aliases = RETAILER_ALIASES.get(label, (store_domain,))
                picked = next((e for e in enum if any(a in str(e).lower() for a in aliases)), None)
                value = picked if picked is not None else store_domain
            args["store"] = value
        if "per_page" in props:
            args["per_page"] = 20
        if "page" in props:
            args["page"] = 1
        return args
    args = {"query": query, "per_page": 20}
    if with_store:
        args["store"] = store_domain
    return args


def _result_error_text(result):
    parts = []
    for content in getattr(result, "content", []) or []:
        text_value = getattr(content, "text", None)
        if text_value:
            parts.append(str(text_value)[:200])
    return " ".join(parts) or "MCP tool returned an error."


async def _mcp_search_all_stores_async(query):
    """One MCP session, one search_products call per retailer. Returns {label: (products, error)}."""
    out = {label: ([], None) for label in SUPPORTED_STORES}
    if not MCP_SDK_AVAILABLE:
        msg = "MCP SDK could not be loaded: " + (MCP_IMPORT_ERROR or "unknown import problem")
        return {label: ([], msg) for label in SUPPORTED_STORES}
    try:
        # Transport yields (read, write[, get_session_id]) depending on SDK version.
        async with _mcp_transport(PRICEININDIA_MCP_URL) as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                props = {}
                try:
                    tools_response = await session.list_tools()
                    for tool in getattr(tools_response, "tools", []) or []:
                        if getattr(tool, "name", "") == "search_products":
                            props = _tool_input_properties(tool)
                            break
                except Exception:
                    props = {}
                for label, domain in SUPPORTED_STORES.items():
                    try:
                        records, last_error = [], None
                        for with_store in (True, False):
                            args = _build_search_arguments(props, query, domain, label, with_store)
                            result = await session.call_tool("search_products", arguments=args)
                            if getattr(result, "isError", False):
                                last_error = _result_error_text(result)
                                continue
                            records = _mcp_payload_to_products(result)
                            last_error = None
                            if records:
                                break
                            snippet = _result_error_text(result) if getattr(result, "content", None) else ""
                            last_error = ("Server returned no parsable product records. " + snippet)[:240]
                        products = [_normalize_mcp_product(r, label, domain) for r in records]
                        out[label] = (products, None if products else last_error)
                    except Exception as exc:  # per-retailer failure must not break others
                        out[label] = ([], f"{type(exc).__name__}: {exc}")
    except BaseException as exc:  # noqa: BLE001 - includes ExceptionGroup from anyio
        inner = getattr(exc, "exceptions", None)
        detail = f"{type(exc).__name__}: {exc}"
        if inner:
            detail = "; ".join(f"{type(e).__name__}: {e}" for e in inner)[:300]
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return {label: ([], f"MCP connection failed ({detail})") for label in SUPPORTED_STORES}
    return out


def _search_priceinindia_with_status(query):
    """Returns (products, status_by_retailer) for Amazon India, Flipkart and Reliance Digital."""
    try:
        raw = _run_async(lambda: _mcp_search_all_stores_async(query)) or {}
    except Exception as exc:
        raw = {label: ([], f"{type(exc).__name__}: {exc}") for label in SUPPORTED_STORES}
    products, status = [], {}
    for label, domain in SUPPORTED_STORES.items():
        retailer_products, error = raw.get(label, ([], "No response"))
        kept = []
        sample = retailer_products[0].get("raw_sample", "") if retailer_products else ""
        for item in retailer_products:
            if not _belongs_to_retailer(item, label, domain):
                continue
            item["source"] = label
            item["match_score"] = product_title_match_score(query, item.get("title", ""))
            if item["match_score"] >= 0.42:
                kept.append(item)
        products.extend(kept)
        status[label] = {"count": len(kept), "error": error or "", "sample": sample, "received": len(retailer_products)}
    return _sort_by_price(_dedupe_products(products)), status


def search_priceinindia_all_stores(query):
    """Search the MCP server once per retailer, with store filters. Returns (products, error_text)."""
    products, status = _search_priceinindia_with_status(query)
    errors = [f"{label}: {info['error']}" for label, info in status.items() if info["error"]]
    return products, " | ".join(errors) if errors else None

# =====================================================
# GOOGLE SHOPPING SEARCH
# =====================================================
def search_live_products(query):
    if not SERPAPI_API_KEY:
        return None, "SerpApi API key is missing. Add it in Streamlit Secrets or .env."
    try:
        client = serpapi.Client(api_key=SERPAPI_API_KEY, timeout=25)
        response = client.search(engine="google_shopping", q=query, gl="in", hl="en", location="India")
        if response.get("error"):
            return None, response.get("error")
        products = []
        for item in response.get("shopping_results", []):
            price_text = item.get("price", "")
            price_value = item.get("extracted_price")
            if price_value is None:
                price_value = parse_price(price_text)
            original_link = item.get("link", "")
            affiliate_link, is_affiliate, affiliate_type = convert_to_affiliate_link(original_link)
            products.append({
                "title": item.get("title", "Product"), "price_text": price_text, "price": price_value,
                "source": item.get("source", "Unknown Seller"), "link": original_link,
                "affiliate_link": affiliate_link, "is_affiliate": is_affiliate, "affiliate_type": affiliate_type,
                "thumbnail": item.get("thumbnail", ""), "rating": item.get("rating"),
                "reviews": item.get("reviews"), "delivery": item.get("delivery", ""), "brand": "", "mrp": None,
                "discount": "", "product_id": "", "highlights": []
            })
        products.sort(key=lambda p: p["price"] if p["price"] is not None else float("inf"))
        return products, None
    except Exception as exc:
        return None, str(exc)

# =====================================================
# CROMA DIRECT SEARCH - flexible response parsing
# =====================================================
def _first_value(item, keys, default=None):
    for key in keys:
        value = item.get(key)
        if value not in (None, "", [], {}):
            return value
    return default

def _croma_product_list(payload):
    """Extract product records from common API response wrappers."""
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("products", "items", "results", "data", "productList", "product_list"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = _croma_product_list(value)
            if nested:
                return nested
    return []

def _normalize_croma_product(item):
    if not isinstance(item, dict):
        return None
    price = parse_price(_first_value(item, ["price", "sellingPrice", "selling_price", "finalPrice", "salePrice", "offerPrice"]))
    mrp = parse_price(_first_value(item, ["mrp", " MRP", "originalPrice", "original_price", "listPrice", "maximumRetailPrice"]))
    image = _first_value(item, ["image", "imageUrl", "image_url", "thumbnail", "thumb", "productImage", "product_image"], "")
    if isinstance(image, dict):
        image = _first_value(image, ["url", "src", "link"], "")
    link = _first_value(item, ["url", "link", "productUrl", "product_url", "pdpUrl", "pdp_url"], "")
    title = _first_value(item, ["name", "title", "productName", "product_name", "displayName"], "Croma Product")
    brand = _first_value(item, ["brand", "brandName", "brand_name"], "")
    discount = _first_value(item, ["discount", "discountText", "discount_text", "discountPercentage", "discount_percentage"], "")
    if isinstance(discount, (int, float)):
        discount = f"{discount:g}%"
    if not discount and price is not None and mrp and mrp > price:
        discount = f"{round((mrp - price) / mrp * 100)}% off"
    product_id = _first_value(item, ["code", "productId", "product_id", "sku", "id"], "")
    rating = _first_value(item, ["rating", "averageRating", "average_rating"], None)
    reviews = _first_value(item, ["reviews", "reviewCount", "review_count"], None)
    highlights = _first_value(item, ["highlights", "features", "keyFeatures"], [])
    return {
        "title": str(title), "brand": brand, "price": price,
        "price_text": f"₹{price:,.0f}" if price is not None else "", "mrp": mrp,
        "discount": discount, "source": "Croma", "link": link,
        "affiliate_link": link, "is_affiliate": False, "affiliate_type": "Standard Link",
        "thumbnail": image, "rating": rating, "reviews": reviews, "delivery": "",
        "product_id": product_id, "highlights": highlights, "match_score": 1.0
    }

def search_croma_products(query):
    if not APISH_KEY:
        return [], "APISH_KEY is missing. Add it to Streamlit Secrets or .env."
    try:
        response = requests.get(CROMA_API_URL, params={"q": query}, headers={"x-api-key": APISH_KEY}, timeout=25)
        response.raise_for_status()
        payload = response.json()
        raw_products = _croma_product_list(payload)
        normalized = [_normalize_croma_product(item) for item in raw_products]
        products = [p for p in normalized if p]
        products.sort(key=lambda p: p["price"] if p["price"] is not None else float("inf"))
        return products, None
    except requests.exceptions.Timeout:
        return [], "Croma API request timed out."
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        return [], f"Croma API returned HTTP {status}. Check API key/endpoint/usage limits."
    except requests.exceptions.RequestException as exc:
        return [], f"Croma API connection error: {exc}"
    except (ValueError, TypeError, AttributeError) as exc:
        return [], f"Croma response parsing error: {exc}"


def search_all_four_retailers(query):
    """Main product-name workflow: Amazon India + Flipkart + Reliance Digital (MCP) + Croma (direct API).
    Returns (products sorted low->high, status_by_retailer)."""
    mcp_products, status = _search_priceinindia_with_status(query)
    croma_raw, croma_error = search_croma_products(query)
    croma_kept = []
    for item in croma_raw:
        link_host = (urlparse(str(item.get("link", ""))).hostname or "").lower().removeprefix("www.")
        if link_host and not (link_host == "croma.com" or link_host.endswith(".croma.com")):
            continue
        item["source"] = "Croma"
        item["match_score"] = product_title_match_score(query, item.get("title", ""))
        if item["match_score"] >= 0.42:
            croma_kept.append(item)
    status["Croma"] = {"count": len(croma_kept), "error": croma_error or ""}
    combined = _sort_by_price(_dedupe_products(mcp_products + croma_kept))
    return combined, status

# =====================================================
# PRICE GRAPHS (higher / lower / middle priced listings)
# =====================================================
_C_LOW, _C_MID, _C_HIGH, _C_INDIGO = "#02a499", "#f8b425", "#ec4561", "#5664d2"

def _style_chart(chart):
    return (chart.configure(background="#ffffff")
            .configure_view(strokeWidth=0)
            .configure_axis(labelColor="#495057", titleColor="#495057", gridColor="#eff0f2", domainColor="#ced4da")
            .configure_legend(labelColor="#495057", titleColor="#495057"))

def show_price_charts(products):
    """Graphs of the listings by price: lowest / middle / highest priced, per retailer and per listing."""
    if not ALT_AVAILABLE:
        return
    rows = sorted([p for p in products if p.get("price") is not None], key=lambda p: p["price"])
    n = len(rows)
    if n < 2:
        return
    st.markdown("### 📈 Price Analysis")
    st.caption("Green = lower priced, yellow = middle priced, red = higher priced (among the listings found).")

    def band(i):
        if n < 3:
            return "Low" if i == 0 else "High"
        return "Low" if i < n / 3 else ("Medium" if i < 2 * n / 3 else "High")

    records = []
    for i, p in enumerate(rows):
        records.append({
            "Rank": i + 1, "Retailer": str(p.get("source") or "Unknown"), "Product": str(p.get("title", ""))[:70],
            "Price": float(p["price"]), "Position": band(i),
        })
    df = pd.DataFrame(records)

    # Per-retailer summary
    summary = df.groupby("Retailer").agg(Lowest=("Price", "min"), Average=("Price", "mean"), Highest=("Price", "max"), Listings=("Price", "count")).reset_index()
    summary = summary.sort_values("Lowest").reset_index(drop=True)
    m = len(summary)
    summary["Tier"] = ["Lowest" if i == 0 else ("Highest" if i == m - 1 else "Middle") for i in range(m)]
    if m == 1:
        summary["Tier"] = ["Lowest"]
    retailer_order = list(summary["Retailer"])

    col_a, col_b = st.columns(2)
    with col_a:
        with st.container(border=True):
            st.markdown("<span class='pcard-marker'></span>", unsafe_allow_html=True)
            st.markdown("**Retailer-wise Lowest Price**")
            base = alt.Chart(summary).encode(y=alt.Y("Retailer:N", sort=retailer_order, title=None))
            bars = base.mark_bar(cornerRadiusEnd=4, size=26).encode(
                x=alt.X("Lowest:Q", title="Lowest price (₹)"),
                color=alt.Color("Tier:N", scale=alt.Scale(domain=["Lowest", "Middle", "Highest"], range=[_C_LOW, _C_MID, _C_HIGH]), legend=alt.Legend(title="Price position", orient="bottom")),
                tooltip=[alt.Tooltip("Retailer:N"), alt.Tooltip("Lowest:Q", format=",.0f", title="Lowest ₹"), alt.Tooltip("Listings:Q"), alt.Tooltip("Tier:N", title="Position")],
            )
            labels = base.mark_text(align="left", dx=4, color="#495057", fontSize=11).encode(x="Lowest:Q", text=alt.Text("Lowest:Q", format=",.0f"))
            st.altair_chart(_style_chart((bars + labels).properties(height=max(150, 52 * m))), use_container_width=True, theme=None)
    with col_b:
        with st.container(border=True):
            st.markdown("<span class='pcard-marker'></span>", unsafe_allow_html=True)
            st.markdown("**Price Spread by Retailer (lowest – average – highest)**")
            base2 = alt.Chart(summary).encode(y=alt.Y("Retailer:N", sort=retailer_order, title=None))
            rule = base2.mark_rule(color=_C_INDIGO, strokeWidth=5, strokeCap="round").encode(x=alt.X("Lowest:Q", title="Price (₹)"), x2="Highest:Q")
            low_pt = base2.mark_circle(color=_C_LOW, size=120, opacity=1).encode(x="Lowest:Q", tooltip=[alt.Tooltip("Retailer:N"), alt.Tooltip("Lowest:Q", format=",.0f", title="Lowest ₹")])
            avg_pt = base2.mark_circle(color=_C_MID, size=120, opacity=1).encode(x="Average:Q", tooltip=[alt.Tooltip("Retailer:N"), alt.Tooltip("Average:Q", format=",.0f", title="Average ₹")])
            high_pt = base2.mark_circle(color=_C_HIGH, size=120, opacity=1).encode(x="Highest:Q", tooltip=[alt.Tooltip("Retailer:N"), alt.Tooltip("Highest:Q", format=",.0f", title="Highest ₹")])
            st.altair_chart(_style_chart((rule + low_pt + avg_pt + high_pt).properties(height=max(150, 52 * m))), use_container_width=True, theme=None)
            st.caption("🟢 lowest  •  🟡 average  •  🔴 highest")

    # All listings, sorted low -> high
    shown = df if n <= 30 else pd.concat([df.head(15), df.tail(15)])
    shown = shown.copy()
    shown["Listing"] = shown.apply(lambda r: f"{int(r['Rank'])}. {r['Retailer']}", axis=1)
    listing_order = list(shown["Listing"])
    with st.container(border=True):
        st.markdown("<span class='pcard-marker'></span>", unsafe_allow_html=True)
        st.markdown("**All Listings by Price (low → high)**")
        chart = alt.Chart(shown).mark_bar(cornerRadiusEnd=3).encode(
            y=alt.Y("Listing:N", sort=listing_order, title=None),
            x=alt.X("Price:Q", title="Price (₹)"),
            color=alt.Color("Position:N", scale=alt.Scale(domain=["Low", "Medium", "High"], range=[_C_LOW, _C_MID, _C_HIGH]), legend=alt.Legend(title="Price position", orient="bottom")),
            tooltip=[alt.Tooltip("Product:N"), alt.Tooltip("Retailer:N"), alt.Tooltip("Price:Q", format=",.0f", title="Price ₹"), alt.Tooltip("Position:N")],
        ).properties(height=max(160, 24 * len(shown)))
        st.altair_chart(_style_chart(chart), use_container_width=True, theme=None)
        if n > 30:
            st.caption(f"Showing the 15 lowest and 15 highest of {n} priced listings.")

    with st.expander("📋 All price records"):
        table = df.copy()
        table["Price"] = table["Price"].map(lambda v: f"₹{v:,.0f}")
        table = table.rename(columns={"Rank": "#", "Position": "Price Position"})
        st.dataframe(table, use_container_width=True, hide_index=True)

# =====================================================
# RESULT CARD DISPLAY (BuyHatke-style product grid, Bharat Price Compare look)
# =====================================================
POPULAR_SEARCHES = ["iPhone 16", "Samsung Galaxy S25", "LG TV", "HP laptop", "Sony headphones"]

def inr(value):
    """Indian digit grouping: 1,23,456."""
    try:
        s = str(int(round(float(value))))
    except (ValueError, TypeError):
        return "₹0"
    if len(s) <= 3:
        return "₹" + s
    head, tail, parts = s[:-3], s[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return "₹" + ",".join(parts + [tail])

def _safe_url(url):
    url = str(url or "").strip()
    return url if url.startswith(("https://", "http://")) else ""

def _price_band_map(products):
    """Great / Fair / Pricey position of each listing relative to the other results."""
    priced = sorted([p for p in products if p.get("price") is not None], key=lambda p: p["price"])
    n, bands = len(priced), {}
    for i, p in enumerate(priced):
        if n < 3:
            bands[id(p)] = "Great price" if i == 0 else "Pricey"
        else:
            bands[id(p)] = "Great price" if i < n / 3 else ("Fair price" if i < 2 * n / 3 else "Pricey")
    return priced, bands

_BAND_CLASS = {"Great price": "g", "Fair price": "f", "Pricey": "p"}

def render_product_card(product, query, lowest_price, bands):
    price = product.get("price")
    is_best = price is not None and lowest_price is not None and price == lowest_price
    img = _clean_image(product.get("thumbnail"))
    img_html = (f'<img src="{html.escape(img, quote=True)}" referrerpolicy="no-referrer" loading="lazy" alt="">'
                if img else '<span class="pc-noimg">🛍️</span>')
    ribbon = '<div class="pc-ribbon">🏆 BEST PRICE</div>' if is_best else ""
    band = bands.get(id(product))
    band_html = f'<span class="pc-band {_BAND_CLASS[band]}">{band}</span>' if band else ""
    store = html.escape(str(product.get("source") or "Seller"))
    title = html.escape(str(product.get("title") or "Product"))
    if price is not None:
        price_html = f'<div class="pc-price">{inr(price)}</div>'
    elif product.get("price_text"):
        price_html = f'<div class="pc-price" style="font-size:18px">{html.escape(str(product["price_text"]))}</div>'
    else:
        price_html = '<div class="pc-meta">Price not available</div>'
    off_html = ""
    mrp = product.get("mrp")
    if mrp is not None and price is not None and mrp > price:
        off_html += f'<span class="pc-mrp">{inr(mrp)}</span>'
    if product.get("discount"):
        d = str(product["discount"])
        off_html += f'<span class="pc-off">{html.escape(d if "off" in d.lower() else d + (" off" if d.endswith("%") else ""))}</span>'
    if off_html:
        off_html = f'<div>{off_html}</div>'
    diff_html = ""
    if price is not None and lowest_price is not None and not is_best:
        diff_html = f'<div class="pc-diff">+{inr(price - lowest_price)} more than best price</div>'
    meta = []
    if product.get("brand"):
        meta.append(html.escape(str(product["brand"])))
    if product.get("rating"):
        meta.append("⭐ " + html.escape(str(product["rating"])))
    if product.get("reviews"):
        meta.append("📝 " + html.escape(str(product["reviews"])))
    if product.get("delivery"):
        meta.append(html.escape(str(product["delivery"])))
    meta_html = f'<div class="pc-meta">{" • ".join(meta)}</div>' if meta else ""
    card_html = (f"<span class='pcard-marker'></span><div class='pc-img'>{ribbon}{img_html}</div>"
                 f"<div><span class='pc-store'>{store}</span>{band_html}</div>"
                 f"<div class='pc-title' title='{title}'>{title}</div>{price_html}{off_html}{diff_html}{meta_html}")
    with st.container(border=True):
        st.markdown(card_html, unsafe_allow_html=True)
        result_url = product.get("link") or product.get("product_link") or product.get("product_url") or ""
        buy_url = _safe_url(product.get("affiliate_link") or result_url)
        if buy_url:
            st.link_button("🛒 BUY NOW", buy_url, use_container_width=True)
            st.caption("Affiliate link • Commission may be earned" if product.get("is_affiliate") else "Retailer product link")
        view_url = _safe_url(result_url) or ("https://www.google.com/search?tbm=shop&q=" + quote_plus(product.get("title", query)))
        st.markdown(f'<a class="pc-view" href="{html.escape(view_url, quote=True)}" target="_blank" rel="noopener noreferrer">🔎 VIEW DEALS</a>', unsafe_allow_html=True)
        highlights = product.get("highlights", [])
        if highlights:
            with st.expander("Product Highlights"):
                if isinstance(highlights, list):
                    for item in highlights:
                        st.write("•", item)
                else:
                    st.write(highlights)

def render_product_grid(products, query, per_row=4):
    priced, bands = _price_band_map(products)
    lowest_price = priced[0]["price"] if priced else None
    for start in range(0, len(products), per_row):
        cols = st.columns(per_row)
        for col, product in zip(cols, products[start:start + per_row]):
            with col:
                render_product_card(product, query, lowest_price, bands)

def show_live_results(products, query, controls=False):
    st.markdown("---")
    st.subheader("🛍️ Product Listings")
    st.caption(f"Search results for: {query}")
    if not products:
        st.warning("No shopping results found for this search.")
        return
    view = list(products)
    if controls:
        sources = sorted({str(p.get("source") or "Unknown") for p in products})
        k = abs(hash(query)) % 10**8
        c1, c2 = st.columns([3, 3])
        with c1:
            sort_choice = st.radio("Sort by", ["Price: Low to High", "Price: High to Low", "Best match"], key=f"sort_{k}", horizontal=True)
        with c2:
            store_choice = st.radio("Store", ["All stores"] + sources, key=f"store_{k}", horizontal=True)
        if store_choice != "All stores":
            view = [p for p in view if str(p.get("source") or "Unknown") == store_choice]
        if sort_choice == "Price: High to Low":
            view.sort(key=lambda p: p.get("price") if p.get("price") is not None else float("-inf"), reverse=True)
        elif sort_choice == "Best match":
            view.sort(key=lambda p: p.get("match_score", 0), reverse=True)
        else:
            _sort_by_price(view)
        if not view:
            st.info("No listings for this store.")
            return
    priced = sorted([p for p in view if p.get("price") is not None], key=lambda p: p["price"])
    if priced:
        lowest, highest = priced[0], priced[-1]
        diff = highest["price"] - lowest["price"] if len(priced) > 1 else 0
        stores = {str(p.get("source") or "Unknown") for p in view}
        st.markdown(
            '<div class="tiles">'
            f'<div class="tile g"><small>🏆 Lowest Found Price</small><b>{inr(lowest["price"])}</b><em>{html.escape(str(lowest.get("source", "")))}</em></div>'
            f'<div class="tile"><small>Highest Found Price</small><b>{inr(highest["price"])}</b><em>{html.escape(str(highest.get("source", "")))}</em></div>'
            f'<div class="tile"><small>Potential Difference</small><b>{inr(diff)}</b><em>you can save</em></div>'
            f'<div class="tile"><small>Listings</small><b>{len(view)}</b><em>{len(stores)} store(s)</em></div>'
            '</div>', unsafe_allow_html=True)
        # Best price at each store
        best_by_store = {}
        for p in priced:
            best_by_store.setdefault(str(p.get("source") or "Unknown"), p["price"])
        chips = "".join(
            f'<div class="bs{" best" if price == lowest["price"] else ""}">{html.escape(name)} • {inr(price)}</div>'
            for name, price in sorted(best_by_store.items(), key=lambda kv: kv[1]))
        st.markdown(f'<div class="chiplabel">Best price at each store</div><div class="bs-row">{chips}</div>', unsafe_allow_html=True)
        success_box(f"Lowest listed price: ₹{lowest['price']:,.0f} at {lowest.get('source','Unknown seller')}")
    show_price_charts(view)
    st.markdown("### 📊 Price Comparison")
    render_product_grid(view, query)

def show_croma_results(products, query):
    st.markdown("---")
    st.subheader("🛍️ Croma Direct API Results")
    st.caption(f"Croma search: {query}")
    if not products:
        st.info("No Croma products returned for this search.")
        return
    priced = [p for p in products if p.get("price") is not None]
    if priced:
        lowest = min(priced, key=lambda p: p["price"])
        success_box(f"Lowest Croma price found: ₹{lowest['price']:,.0f}")
    render_product_grid(products, query)

# =====================================================
# COMBINED RETAILER RESULTS (Amazon India • Flipkart • Reliance Digital • Croma)
# =====================================================
def show_mcp_results(products, query, error=None, status=None):
    st.markdown("---")
    st.subheader("🛍️ Amazon India • Flipkart • Reliance Digital • Croma")
    st.caption(f"Live retailer search: {query}")
    # Clear per-retailer status so a retailer with no data is never presented as successful.
    if status:
        chips = []
        for label in ALL_RETAILER_LABELS:
            info = status.get(label)
            if info is None:
                cls, txt = "", "not searched"
            elif info.get("count"):
                cls, txt = "ok", f"{info['count']} listing(s)"
            elif info.get("error"):
                cls, txt = "err", "no results (search error)"
            else:
                cls, txt = "", "no matching listings found"
            chips.append(f'<div class="st-chip {cls}"><b>{html.escape(label)}</b><span>{txt}</span></div>')
        st.markdown('<div class="st-row">' + "".join(chips) + '</div>', unsafe_allow_html=True)
    if products:
        show_live_results(products, query, controls=True)
    else:
        st.warning("No retailer-filtered product listings were returned.")
    diagnostics = []
    if status:
        diagnostics = [f"{label}: {info['error']}" for label, info in status.items() if info.get("error")]
    elif error:
        diagnostics = [error]
    samples = []
    if status:
        samples = [(label, info.get("sample", ""), info.get("received", 0), info.get("count", 0)) for label, info in status.items() if info.get("sample")]
    if diagnostics or samples:
        with st.expander("Search diagnostics"):
            for line in diagnostics:
                st.caption(line)
            for label, sample, received, kept_count in samples:
                st.caption(f"{label}: {received} record(s) received from server, {kept_count} kept after retailer/title filtering. Sample record:")
                st.code(sample, language="json")


def run_product_search(query):
    """Shared by Home and Compare Products pages: runs all four retailers and stores results."""
    with st.spinner("Searching Amazon India, Flipkart, Reliance Digital and Croma..."):
        try:
            results, status = search_all_four_retailers(query)
        except Exception as exc:  # never crash the app
            results = []
            status = {label: {"count": 0, "error": f"{type(exc).__name__}: {exc}"} for label in ALL_RETAILER_LABELS}
    st.session_state.mcp_results = results or []
    st.session_state.mcp_query = query
    st.session_state.retailer_status = status
    st.session_state.mcp_error = " | ".join(f"{k}: {v['error']}" for k, v in status.items() if v.get("error"))
    st.session_state.live_results = []
    st.session_state.croma_results = []
    st.session_state.croma_error = status.get("Croma", {}).get("error", "")
    st.session_state.last_query = query
    st.session_state.search_history.append({"query": query, "time": datetime.now().strftime("%d-%m-%Y %H:%M")})
    return results

# =====================================================
# TOP NAVIGATION (replaces the sidebar)
# =====================================================
st.markdown("""\
<div class="topbar"><div class="brand-name">🛒 Bharat<b>Compare</b></div><div class="top-tag">INDIA'S PRODUCT PRICE INTELLIGENCE</div></div>
<div class="tricolor"></div>
""", unsafe_allow_html=True)
menu = st.radio("MAIN MENU", ["🏠 Home", "🔍 Compare Products", "🔥 Best Deals", "📊 Price History", "❤️ Wishlist", "ℹ️ About"],
                horizontal=True, label_visibility="collapsed", key="main_menu")

# =====================================================
# HOME PAGE
# =====================================================
if menu == "🏠 Home":
    st.markdown("""\
    <div class="hero2">
      <div class="hero2-tag">SMART SHOPPING FOR EVERY INDIAN</div>
      <div class="hero2-title">Don't Pay More.<br><span>Find The Best Deal.</span></div>
      <p>Compare products and prices across Amazon India, Flipkart, Reliance Digital and Croma.</p>
    </div>
    """, unsafe_allow_html=True)
    with st.form("home_search_form"):
        search_col, button_col = st.columns([4, 1.3])
        with search_col:
            home_query = st.text_input("Product Name", placeholder="Example: Samsung Galaxy S25 256GB", label_visibility="collapsed")
        with button_col:
            home_search = st.form_submit_button("🔎 SEARCH LIVE PRICES", use_container_width=True, type="primary")
    st.markdown("<div class='store-strip'><span>Compare across</span><b>Amazon India</b><b>Flipkart</b><b>Reliance Digital</b><b>Croma</b></div>", unsafe_allow_html=True)
    if home_search:
        st.session_state.custom_affiliate_url = ""
        st.session_state.live_results = []
        st.session_state.croma_results = []
        st.session_state.croma_error = ""
        if not home_query.strip():
            st.warning("Please enter a product name.")
        else:
            run_product_search(home_query.strip())
    st.markdown("<div class='chiplabel'>🔥 Popular searches</div>", unsafe_allow_html=True)
    pop_cols = st.columns(len(POPULAR_SEARCHES))
    for pop_index, (pop_col, pop_query) in enumerate(zip(pop_cols, POPULAR_SEARCHES)):
        if pop_col.button(pop_query, key=f"pop_{pop_index}", use_container_width=True):
            run_product_search(pop_query)
    if st.session_state.mcp_query:
        show_mcp_results(st.session_state.mcp_results, st.session_state.mcp_query, st.session_state.mcp_error, st.session_state.retailer_status)
    else:
        st.markdown("""\
        <div class="how">
          <div><b>1 • Search</b>Type a product name, or paste a shopping link on the Compare page.</div>
          <div><b>2 • We scan 4 stores</b>Amazon India, Flipkart, Reliance Digital and Croma are checked live.</div>
          <div><b>3 • Buy at the lowest price</b>See Great / Fair / Pricey tags and price graphs, then tap BUY NOW.</div>
        </div>
        """, unsafe_allow_html=True)
    st.markdown("---")
    st.markdown("## ⚡ Powerful Features")
    feature_data = [
        ("💰", "Price Comparison", "Compare listings from Amazon India, Flipkart, Reliance Digital and Croma."),
        ("🎟️", "Offers & Coupons", "Discover deals when available in search results."),
        ("🤖", "Product Matching", "Find products using shopping search results."),
        ("📉", "Price History", "Historical tracking will be added in a future update."),
        ("🎁", "Combo Offers", "Explore promotions when available."),
        ("🔔", "Price Alerts", "Price alert system is planned for a future update.")
    ]
    cols = st.columns(3)
    for i, feature in enumerate(feature_data):
        with cols[i % 3]:
            st.markdown(f"<div class='feature-card'><div>{feature[0]}</div><div class='feature-title'>{feature[1]}</div><div class='feature-description'>{feature[2]}</div></div>", unsafe_allow_html=True)
    st.markdown("## 🛍️ Shopping Platforms")
    platform_cols = st.columns(3)
    for index, platform_name in enumerate(PLATFORMS.values()):
        with platform_cols[index % 3]:
            st.markdown(f"<div class='platform-card'>🛒 {platform_name}<div class='platform-status'>Search availability depends on live results</div></div>", unsafe_allow_html=True)

# =====================================================
# COMPARE PRODUCTS PAGE
# =====================================================
elif menu == "🔍 Compare Products":
    st.title("🔍 Compare Products")
    st.write("Search a product name or analyze a supported shopping URL.")
    search_type = st.radio("Choose Search Method", ["Product Name", "Shopping URL"], horizontal=True)
    if search_type == "Product Name":
        st.markdown("### 🔎 Search Product")
        with st.form("live_product_search"):
            product_name = st.text_input("Product Name", placeholder="Example: iPhone 16 128GB")
            search_button = st.form_submit_button("🔍 SEARCH LIVE PRODUCTS", use_container_width=True, type="primary")
        if search_button:
            st.session_state.custom_affiliate_url = ""
            st.session_state.live_results = []
            st.session_state.croma_results = []
            st.session_state.croma_error = ""
            if not product_name.strip():
                st.warning("Please enter a product name.")
            else:
                found = run_product_search(product_name.strip())
                success_box(f"{len(found or [])} retailer-filtered listings returned.")
        if st.session_state.mcp_query:
            show_mcp_results(st.session_state.mcp_results, st.session_state.mcp_query, st.session_state.mcp_error, st.session_state.retailer_status)
    else:
        st.markdown("### 🔗 Analyze Shopping URL")
        compare_url = st.text_input("Enter Product URL", value=st.session_state.product_url, placeholder="https://www.amazon.in/...")
        if st.button("ANALYZE PRODUCT URL", use_container_width=True, type="primary"):
            st.session_state.live_results = []
            st.session_state.croma_results = []
            st.session_state.croma_error = ""
            st.session_state.url_comparison_results = []
            product, error = analyze_product_url(compare_url)
            if error:
                st.error(error)
            else:
                st.session_state.product_url = product["url"]
                st.session_state.custom_affiliate_url = product["url"]
                success_box(f"Valid {product['platform']} product URL.")
                st.markdown("### 🔗 Your Submitted Product")
                st.caption("This button opens the exact product URL you entered.")
                if product["url"].startswith(("https://", "http://")):
                    st.link_button("🛒 BUY NOW — SUBMITTED LINK", product["url"], use_container_width=True)
                details = extract_product_details_from_url(product["url"])
                extracted_query = details["title"] or product_query_from_url(product["url"])
                asin = details.get("asin", "")
                st.markdown("### Identified Product (URL-based)")
                st.write(extracted_query or "Product title could not be extracted from this URL.")
                if asin:
                    st.caption(f"Amazon product ID (ASIN): {asin}")
                st.markdown("### 🧾 Original Product from Your Link")
                st.caption("This is the exact URL you submitted. Search results below are candidate matches, not guaranteed identical products.")
                original_buy_url, original_is_affiliate, _ = convert_to_affiliate_link(product["url"])
                st.link_button("🛒 BUY NOW — ORIGINAL PRODUCT", original_buy_url or product["url"], use_container_width=True)
                if original_is_affiliate:
                    st.caption("Amazon affiliate tracking tag attached (if configured in app secrets).")
                queries = []
                if asin:
                    queries.append(asin)
                if extracted_query and extracted_query.lower() not in [q.lower() for q in queries]:
                    queries.append(extracted_query)
                google_candidates, croma_candidates, mcp_candidates = [], [], []
                google_search_error, croma_search_error, mcp_search_error = "", "", ""
                with st.spinner("Searching Amazon India, Flipkart, Reliance Digital, Croma and Google Shopping for matching listings..."):
                    for candidate_query in queries[:2]:
                        g_results, g_error = search_live_products(candidate_query)
                        if g_error:
                            google_search_error = g_error
                        else:
                            google_candidates.extend(g_results or [])
                        c_results, c_error = search_croma_products(candidate_query)
                        if c_error:
                            croma_search_error = c_error
                        else:
                            croma_candidates.extend(c_results or [])
                    if extracted_query:
                        try:
                            m_results, m_error = search_priceinindia_all_stores(extracted_query)
                        except Exception as exc:
                            m_results, m_error = [], str(exc)
                        if m_error:
                            mcp_search_error = m_error
                        mcp_candidates.extend(m_results or [])
                # Deduplicate combined candidates by title/source/link.
                all_candidates = mcp_candidates + google_candidates + croma_candidates
                unique_candidates = _dedupe_products(all_candidates)
                matches = filter_comparison_matches(extracted_query, unique_candidates, minimum_score=0.48) if extracted_query else []
                submitted_lower = product["url"].lower().rstrip("/")
                matches = [m for m in matches if (m.get("link", "").lower().rstrip("/") != submitted_lower)]
                matches.sort(key=lambda p: (p.get("match_score", 0), p.get("price") is not None), reverse=True)
                st.markdown("### 🌐 Cross-Store Comparison")
                st.caption("Listings are filtered by title similarity. Verify model, specifications and seller before buying.")
                if matches:
                    google_matches = _sort_by_price([p for p in matches if p.get("source") != "Croma"])
                    croma_matches = _sort_by_price([p for p in matches if p.get("source") == "Croma"])
                    if google_matches:
                        show_live_results(google_matches, extracted_query)
                    if croma_matches:
                        show_croma_results(croma_matches, extracted_query)
                else:
                    st.warning("No sufficiently similar listings found. Unrelated products are hidden to avoid misleading comparisons.")
                    if unique_candidates:
                        with st.expander("See unfiltered candidate titles"):
                            for candidate in unique_candidates[:8]:
                                st.write(candidate.get("title", "Product"), "—", candidate.get("source", ""), candidate.get("price_text", ""))
                if google_search_error:
                    st.caption("Google Shopping note: " + google_search_error)
                if croma_search_error:
                    st.caption("Croma note: " + croma_search_error)
                if mcp_search_error:
                    st.caption("Retailer search note: " + mcp_search_error)
                st.code(product["url"])

# =====================================================
# BEST DEALS
# =====================================================
elif menu == "🔥 Best Deals":
    st.title("🔥 Best Deals")
    all_deals = list(st.session_state.live_results or []) + list(st.session_state.croma_results or []) + list(st.session_state.mcp_results or [])
    if all_deals:
        st.write("Deals from your most recent search:")
        priced = [p for p in all_deals if p.get("price") is not None]
        priced.sort(key=lambda p: p["price"])
        if priced:
            for p in priced[:10]:
                st.markdown(f"**{p.get('title','Product')}**  \nSeller: {p.get('source','')}  \nPrice: ₹{p['price']:,.0f}")
                deal_url = p.get("affiliate_link") or p.get("link") or ""
                if deal_url.startswith(("https://", "http://")):
                    st.link_button("🛒 BUY NOW" if p.get("is_affiliate") else "VIEW DEAL", deal_url)
                    if p.get("is_affiliate"):
                        st.caption("Affiliate link")
                st.divider()
        else:
            st.info("No priced products available yet.")
    else:
        st.info("Search a product first to see deals here.")

# =====================================================
# PLACEHOLDER PAGES
# =====================================================
elif menu == "📊 Price History":
    st.title("📊 Price History")
    st.info("Historical prices will be available after a price database and scheduled price tracking are implemented.")
elif menu == "❤️ Wishlist":
    st.title("❤️ My Wishlist")
    st.info("Wishlist database and user accounts are planned for a future update.")
elif menu == "ℹ️ About":
    st.title("ℹ️ About Bharat Price Compare")
    st.markdown("""\
    ### Smart Shopping. Better Savings.
    Bharat Price Compare helps users search shopping listings and compare prices from available online merchants.
    **Our goals:** Find products online, compare listed prices, discover sellers, find lower-priced options, and make smarter shopping decisions.
    **Our Mission:** Help every Indian customer shop smarter.
    """)

# =====================================================
# SEARCH HISTORY + FOOTER
# =====================================================
if st.session_state.search_history:
    with st.expander("🕘 Recent Searches"):
        for item in reversed(st.session_state.search_history[-10:]):
            st.write(item)

st.markdown("""\
<div class="footer"><b>Bharat Price Compare</b><br>Smart Shopping. Better Savings.<br><br>Made for India 🇮🇳<br><br>Supported platforms: Flipkart • Amazon India • Reliance Digital • Croma<br>Version 1.6.0 | PriceInIndia MCP + Croma Integration<br><br>© 2026 Bharat Price Compare. All Rights Reserved.</div>
""", unsafe_allow_html=True)
st.markdown("---")
st.markdown("<h3 style='text-align:center;'>Affiliate Disclosure</h3>", unsafe_allow_html=True)
st.caption("Some shopping links may be affiliate links. Bharat Price Compare may earn commission from qualifying purchases. Prices and availability can change; verify details on the retailer page.")
st.markdown("---")
