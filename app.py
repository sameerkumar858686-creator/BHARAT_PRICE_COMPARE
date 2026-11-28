# ============================================================
# BHARAT PRICE COMPARE - Updated product search app
# Retailers: Amazon India, Flipkart, Reliance Digital, Croma
# MCP SDK v2 transport: streamable_http_client
# ============================================================

import streamlit as st
import asyncio
import os
import re
import json
from urllib.parse import urlparse
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(page_title="Bharat Price Compare", page_icon="🛍️", layout="wide")

# ---------- Configuration ----------
PRICEININDIA_MCP_URL = "https://mcp.priceinindia.website/mcp"
def get_config_value(name):
    # Safely read Streamlit secrets; local .env remains supported as fallback.
    try:
        value = st.secrets.get(name, "")
        if value:
            return str(value)
    except Exception:
        pass
    return os.getenv(name, "")


SERPAPI_API_KEY = get_config_value("SERPAPI_API_KEY")
APISH_KEY = get_config_value("APISH_KEY")
CROMA_API_URL = "https://api.api.sh/croma/v1/search"

RETAILERS = {
    "Amazon India": "amazon.in",
    "Flipkart": "flipkart.com",
    "Reliance Digital": "reliancedigital.in",
    "Croma": "croma.com",
}



# ---------- Optional MCP SDK v2 ----------
try:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    MCP_AVAILABLE = True
    MCP_IMPORT_ERROR = ""
except Exception as exc:
    MCP_AVAILABLE = False
    MCP_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


def money(value):
    try:
        return f"₹{int(float(value)):,}"
    except Exception:
        return "Price unavailable"


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _payload_to_list(result):
    """Convert MCP result content into product-like records."""
    content = getattr(result, "content", None) or []
    records = []
    for block in content:
        text = getattr(block, "text", None)
        if not text:
            continue
        try:
            payload = json.loads(text)
        except Exception:
            continue
        if isinstance(payload, list):
            records.extend(payload)
        elif isinstance(payload, dict):
            for key in ("products", "results", "items", "data"):
                if isinstance(payload.get(key), list):
                    records.extend(payload[key])
                    break
            else:
                records.append(payload)
    return records


def normalize_product(raw, retailer):
    title = clean_text(raw.get("title") or raw.get("name") or raw.get("product_name"))
    price_raw = raw.get("price") or raw.get("current_price") or raw.get("selling_price") or raw.get("sale_price")
    try:
        price = float(re.sub(r"[^0-9.]", "", str(price_raw))) if price_raw is not None else None
    except Exception:
        price = None
    link = raw.get("link") or raw.get("url") or raw.get("product_url") or ""
    image = raw.get("image") or raw.get("thumbnail") or raw.get("image_url") or ""
    if not title:
        return None
    return {"retailer": retailer, "title": title, "price": price, "link": link, "image": image}



async def mcp_search_one(query, retailer, domain):
    if not MCP_AVAILABLE:
        return [], f"MCP SDK import failed: {MCP_IMPORT_ERROR}"
    try:
        async with streamable_http_client(PRICEININDIA_MCP_URL) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool("search_products", arguments={
                    "query": query,
                    "brand": "",
                    "store": domain,
                    "category": "",
                    "min_price": None,
                    "max_price": None,
                    "sort": "relevance",
                    "page": 1,
                    "per_page": 20,
                })
                if getattr(result, "isError", False):
                    return [], f"{retailer}: MCP search tool returned an error"
                products = []
                for raw in _payload_to_list(result):
                    item = normalize_product(raw, retailer)
                    if item:
                        products.append(item)
                return products, None
    except Exception as exc:
        return [], f"{retailer}: {type(exc).__name__}: {exc}"



async def mcp_search_all(query):
    # Croma is handled by its own API below; MCP targets the other 3 retailers.
    targets = [(name, domain) for name, domain in RETAILERS.items() if name != "Croma"]
    tasks = [mcp_search_one(query, name, domain) for name, domain in targets]
    return await asyncio.gather(*tasks, return_exceptions=True)


def search_mcp(query):
    try:
        responses = asyncio.run(mcp_search_all(query))
    except Exception as exc:
        return [], f"MCP search failed: {type(exc).__name__}: {exc}"
    results, errors = [], []
    for response in responses:
        if isinstance(response, Exception):
            errors.append(str(response))
            continue
        items, err = response
        results.extend(items)
        if err:
            errors.append(err)
    return results, " | ".join(errors) if errors else None



def search_croma(query):
    """Croma API search. Requires APISH_KEY in secrets/.env if the endpoint enforces it."""
    if not APISH_KEY:
        return [], "Croma API key (APISH_KEY) is not configured."
    try:
        import requests
        response = requests.get(
            CROMA_API_URL,
            params={"query": query},
            headers={"x-api-key": APISH_KEY, "Authorization": APISH_KEY},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, list):
            raw_products = payload
        elif isinstance(payload, dict):
            raw_products = next((payload.get(k) for k in ("products", "results", "data", "items") if isinstance(payload.get(k), list)), [])
        else:
            raw_products = []
        items = []
        for raw in raw_products:
            item = normalize_product(raw, "Croma")
            if item:
                items.append(item)
        return items, None
    except Exception as exc:
        return [], f"Croma API: {type(exc).__name__}: {exc}"



def search_google_shopping(query, domains):
    """Optional Google Shopping fallback via SerpAPI, retailer-filtered by URL host."""
    if not SERPAPI_API_KEY:
        return [], "SerpAPI key not configured; Google Shopping fallback disabled."
    try:
        import requests
        response = requests.get("https://serpapi.com/search.json", params={
            "engine": "google_shopping", "q": query, "api_key": SERPAPI_API_KEY,
        }, timeout=25)
        response.raise_for_status()
        payload = response.json()
        raw_products = payload.get("shopping_results", [])
        output = []
        for raw in raw_products:
            title = clean_text(raw.get("title"))
            link = raw.get("link") or raw.get("product_link") or ""
            host = (urlparse(link).hostname or "").lower().replace("www.", "")
            retailer = next((name for name, domain in domains.items() if host == domain or host.endswith("." + domain)), None)
            if not retailer:
                source = clean_text(raw.get("source"))
                retailer = next((name for name in domains if name.lower() in source.lower()), None)
            if not retailer or not title:
                continue
            price_text = raw.get("price") or raw.get("extracted_price")
            try:
                price = float(re.sub(r"[^0-9.]", "", str(price_text))) if price_text is not None else None
            except Exception:
                price = None
            output.append({"retailer": retailer, "title": title, "price": price, "link": link, "image": raw.get("thumbnail", "")})
        return output, None
    except Exception as exc:
        return [], f"Google Shopping fallback: {type(exc).__name__}: {exc}"



def combine_and_dedupe(primary, fallback):
    merged = list(primary) + list(fallback)
    unique = []
    seen = set()
    for p in merged:
        key = (p.get("retailer", "").lower(), p.get("title", "").lower(), p.get("link", "").lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(p)
    unique.sort(key=lambda x: x.get("price") if x.get("price") is not None else float("inf"))
    return unique


def show_results(products, query, diagnostics=None):
    st.markdown(f"## Results for: **{query}**")
    if not products:
        st.warning("No product listings were returned from the connected search sources.")
        st.info("This is a source availability issue—not a demo price. Try a more specific product query, or check your API connection.")
        if diagnostics:
            with st.expander("Search diagnostics"):
                st.write(diagnostics)
        return

    priced = [p for p in products if p.get("price") is not None]
    if priced:
        lowest = min(priced, key=lambda x: x["price"])
        st.success(f"Lowest returned price: {money(lowest['price'])} • {lowest['retailer']}")
    st.caption(f"Found {len(products)} listings. Prices shown are source-returned and may change at the retailer.")

    for p in products:
        with st.container(border=True):
            cols = st.columns([1, 3, 1.5])
            with cols[0]:
                if p.get("image"):
                    st.image(p["image"], use_container_width=True)
            with cols[1]:
                st.markdown(f"**{p['title']}**")
                st.caption(p["retailer"])
                if p.get("link"):
                    st.markdown(f"[Open product listing]({p['link']})")
            with cols[2]:
                st.markdown(f"### {money(p.get('price'))}")
                if priced and p.get("price") == lowest["price"]:
                    st.success("Lowest returned price")

    if diagnostics:
        with st.expander("Search diagnostics"):
            st.write(diagnostics)


# ---------- UI ----------
st.markdown("<style>.stApp{background:#0b1020}.block-container{max-width:1200px}.price-hero{padding:1.6rem 1.8rem;border:1px solid #27314d;border-radius:18px;background:linear-gradient(120deg,#121d35,#16263f)}</style>", unsafe_allow_html=True)
st.markdown("<div class='price-hero'><h1>🇮🇳 Bharat Price Compare</h1><h3>Don't Pay More. Find The Best Deal.</h3><p>Compare product listings from Indian shopping platforms.</p></div>", unsafe_allow_html=True)

with st.sidebar:
    st.header("Shopping Platforms")
    for retailer in RETAILERS:
        st.write("• " + retailer)
    st.divider()
    st.caption("Data is fetched from connected sources. Availability and prices are not guaranteed.")


query = st.text_input("Search product", placeholder="e.g. Samsung Galaxy S25 256GB", key="product_query")
if st.button("🔎 Search and Compare", type="primary", disabled=not query.strip()):
    with st.spinner("Searching product listings across connected sources..."):
        mcp_results, mcp_error = search_mcp(query.strip())
        croma_results, croma_error = search_croma(query.strip())
        # SerpAPI fallback also searches across retailer listings, if key is set.
        fallback_results, fallback_error = search_google_shopping(query.strip(), RETAILERS)
        merged = combine_and_dedupe(mcp_results + croma_results, fallback_results)
        diagnostics = "\n".join(x for x in [mcp_error, croma_error, fallback_error] if x)
        st.session_state["comparison_results"] = merged
        st.session_state["comparison_query"] = query.strip()
        st.session_state["comparison_diagnostics"] = diagnostics

if st.session_state.get("comparison_query"):
    show_results(
        st.session_state.get("comparison_results", []),
        st.session_state.get("comparison_query", ""),
        st.session_state.get("comparison_diagnostics", ""),
    )

st.markdown("---")
st.caption("Bharat Price Compare • Search results are subject to retailer/source availability and can change.")
