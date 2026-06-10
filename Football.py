from playwright.sync_api import sync_playwright
import time
import re
import os
from datetime import datetime

# === NASTAVENÍ ===
URL_TURNAJE = "https://www.oddsportal.com/football/world/world-championship-2026/"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# === BODOVACÍ SYSTÉM ===
BODY_PRESNE = 10
BODY_ROZDIL_NEBO_POCET_S_VITEZEM = 6
BODY_VITEZ = 4
BODY_POCET_GOLU = 2

def spocitej_body(tip_d, tip_h, real_d, real_h):
    if tip_d == real_d and tip_h == real_h: return BODY_PRESNE
    tip_v = 1 if tip_d > tip_h else (2 if tip_h > tip_d else 0)
    real_v = 1 if real_d > real_h else (2 if real_h > real_d else 0)
    if tip_v == real_v:
        if tip_v != 0 and (tip_d - tip_h) == (real_d - real_h): return BODY_ROZDIL_NEBO_POCET_S_VITEZEM
        if (tip_d + tip_h) == (real_d + real_h): return BODY_ROZDIL_NEBO_POCET_S_VITEZEM
        return BODY_VITEZ
    if (tip_d + tip_h) == (real_d + real_h): return BODY_POCET_GOLU
    return 0

def vyparsuj_kurzy(text):
    kurzy = {}
    radky = [r.strip() for r in text.split('\n') if r.strip()]
    last_kurz_idx = -1
    
    for i, radek in enumerate(radky):
        if re.match(r'^\d+:\d+$', radek):
            for j in range(1, 6):
                idx = i + j
                if idx < len(radky) and idx > last_kurz_idx:
                    val = radky[idx]
                    if "." in val and val.replace(".", "").isdigit():
                        kurz = float(val)
                        if 2.0 <= kurz <= 500.0:
                            kurzy[radek] = kurz
                            last_kurz_idx = idx
                        break
    return kurzy

def kalkuluj_evp(kurzy_dict):
    if not kurzy_dict: return []
    
    implied = {s: 1/float(k) for s, k in kurzy_dict.items()}
    margin = sum(implied.values())
    
    if margin < 0.50:
        print(f"   ⚠️ Záchranná brzda: Neúplná data ({margin*100:.1f}%). Přeskakuji...")
        return []
        
    if margin <= 1.0:
        real = implied
    else:
        n = 1.0
        step = 0.001
        for _ in range(1000):
            if sum(p**n for p in implied.values()) <= 1.0:
                break
            n += step
        real = {s: p**n for s, p in implied.items()}
        
    total_real = sum(real.values())
    real = {s: p/total_real for s, p in real.items()}
    
    res = []
    for tip, _ in real.items():
        try:
            tip_d, tip_h = map(int, tip.split(":"))
            evp = sum(spocitej_body(tip_d, tip_h, *map(int, real_s.split(":"))) * p for real_s, p in real.items())
            res.append({"tip": tip, "kurz": kurzy_dict[tip], "evp": evp, "sance": real[tip] * 100})
        except: pass
    return sorted(res, key=lambda x: x["evp"], reverse=True)

def ziskej_dnesni_zapasy(page):
    print(f"🌍 Načítám přehled: {URL_TURNAJE}")
    page.goto(URL_TURNAJE, wait_until="load")
    
    try: page.wait_for_selector("a[href*='/football/']", timeout=10000)
    except: pass
    
    print("⏳ Simuluji posun myší dolů (Lazy Loading) pro zobrazení všech zápasů...")
    for _ in range(6):
        page.evaluate("window.scrollBy(0, 1500);")
        time.sleep(1.5)
    
    hrefs = page.evaluate("() => Array.from(document.querySelectorAll('a')).map(a => a.href)")
    
    cs_links = []
    for h in hrefs:
        match = re.search(r'(https://www\.oddsportal\.com/football/h2h/[^/]+/[^/]+/)#([a-zA-Z0-9]{8})', h)
        if match:
            cs_url = f"{match.group(1)}#{match.group(2)}:cs;2"
            if cs_url not in cs_links:
                cs_links.append(cs_url)
                
    print(f"🔍 Nalezeno {len(cs_links)} zápasů.")
    return cs_links

def zpracuj_detail_zapasu(page, url):
    print(f"\n🏟️ Otvírám data zápasu...")
    try:
        page.goto(url, wait_until="domcontentloaded")
        time.sleep(5) 
        
        nazev_zapasu = "Neznámý zápas"
        try:
            title = page.title()
            if " Betting" in title:
                nazev_zapasu = title.split(" Betting")[0].strip().replace(" - ", " vs ")
            else:
                h1_text = page.locator("h1").first.inner_text()
                if h1_text and "-" in h1_text:
                    nazev_zapasu = h1_text.strip().replace(" - ", " vs ")
                elif " H2H" in title:
                    nazev_zapasu = title.split(" H2H")[0].strip().replace(" - ", " vs ")
        except: pass
        
        print(f"   ► Detekován zápas: {nazev_zapasu}")

        obsah = page.inner_text("body")
        kurzy = vyparsuj_kurzy(obsah)
        
        if not kurzy:
            print("   ❌ Kurzy nenalezeny.")
            return None

        nejlepsi = kalkuluj_evp(kurzy)
        if nejlepsi:
            top_5 = nejlepsi[:5]
            print(f"   ✅ Top tip: {top_5[0]['tip']} | Kurz: {top_5[0]['kurz']}")
            return {
                "zapas": nazev_zapasu,
                "top_tip": top_5[0],
                "ostatni_tipy": top_5[1:] 
            }
    except Exception as e:
        print(f"   ⚠️ Chyba: {e}")
    return None

def vygeneruj_html(reporty):
    cas_aktualizace = datetime.now().strftime("%d. %m. %Y v %H:%M")
    
    html_obsah = f"""<!DOCTYPE html>
<html lang="cs">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>EVP Radar | Analytický Dashboard</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
        
        body {{ 
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; 
            background-color: #f8fafc; 
            color: #334155; 
            margin: 0; 
            padding: 40px 20px; 
            -webkit-font-smoothing: antialiased;
        }}
        .container {{ 
            max-width: 1000px; 
            margin: 0 auto; 
            background: #ffffff; 
            border-radius: 20px; 
            box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.05), 0 8px 10px -6px rgba(0, 0, 0, 0.01); 
            overflow: hidden; 
            border: 1px solid #e2e8f0; 
        }}
        .header {{ 
            background: #ffffff; 
            padding: 40px 30px; 
            text-align: center; 
            border-bottom: 1px solid #f1f5f9; 
        }}
        h1 {{ 
            margin: 0; 
            font-size: 32px; 
            color: #0f172a; 
            font-weight: 800; 
            letter-spacing: -0.025em; 
        }}
        .subtitle {{ 
            margin-top: 10px; 
            color: #64748b; 
            font-size: 16px; 
            font-weight: 500; 
        }}
        table {{ 
            width: 100%; 
            border-collapse: collapse; 
        }}
        th, td {{ 
            padding: 20px 24px; 
            text-align: left; 
            border-bottom: 1px solid #f1f5f9; 
        }}
        th {{ 
            background-color: #f8fafc; 
            font-weight: 600; 
            color: #475569; 
            font-size: 13px; 
            text-transform: uppercase; 
            letter-spacing: 0.05em; 
            border-bottom: 2px solid #e2e8f0; 
        }}
        .main-row {{ 
            cursor: pointer; 
            transition: background-color 0.15s ease; 
        }}
        .main-row:hover {{ 
            background-color: #f8fafc; 
        }}
        .toggle-icon {{ 
            display: inline-block; 
            width: 24px; 
            font-size: 12px; 
            color: #94a3b8; 
            transition: transform 0.3s ease; 
        }}
        .expanded .toggle-icon {{ 
            transform: rotate(180deg); 
            color: #3b82f6; 
        }}
        
        /* Styly pro rozbalovací sekci */
        .details-row {{ 
            display: none; 
            background-color: #ffffff; 
        }}
        .details-content {{ 
            padding: 20px; 
            margin: 12px 24px 24px 24px; 
            background: #f8fafc; 
            border-radius: 12px; 
            border: 1px solid #e2e8f0; 
            box-shadow: inset 0 2px 4px rgba(0,0,0,0.02);
        }}
        .details-title {{ 
            font-size: 13px; 
            color: #64748b; 
            margin-bottom: 12px; 
            font-weight: 600; 
            letter-spacing: 0.5px; 
        }}
        .details-table {{ 
            width: 100%; 
            border-collapse: collapse; 
        }}
        .details-table th, .details-table td {{ 
            padding: 12px 16px; 
            border-bottom: 1px solid #e2e8f0; 
            font-size: 14px; 
        }}
        .details-table th {{ 
            background: transparent; 
            padding-top: 0; 
            border-bottom: 1px solid #cbd5e1;
        }}
        .details-table tr:last-child td {{ 
            border-bottom: none; 
        }}
        
        /* Odznáčky a hodnoty */
        .tip-badge {{ 
            background-color: #eff6ff; 
            color: #2563eb; 
            padding: 6px 14px; 
            border-radius: 8px; 
            font-weight: 700; 
            font-size: 15px; 
            display: inline-block; 
            text-align: center; 
            min-width: 35px; 
            border: 1px solid #bfdbfe;
        }}
        .tip-badge-alt {{ 
            background-color: #ffffff; 
            color: #475569; 
            border: 1px solid #cbd5e1; 
            font-size: 14px; 
            padding: 4px 12px; 
            font-weight: 600;
        }}
        .match-name {{ 
            font-weight: 600; 
            color: #1e293b; 
            font-size: 16px; 
        }}
        .evp-val {{ 
            color: #059669; 
            font-weight: 700; 
            font-size: 16px; 
        }}
        .evp-val-alt {{ 
            color: #10b981; 
            font-size: 15px; 
            font-weight: 500;
        }}
        .sance-val {{ 
            color: #64748b; 
            font-weight: 500;
        }}
        .footer {{ 
            padding: 24px; 
            text-align: center; 
            font-size: 14px; 
            color: #94a3b8; 
            background-color: #ffffff; 
            border-top: 1px solid #f1f5f9; 
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>⚽ EVP Radar 2.0</h1>
            <div class="subtitle">Analytický model predikce výsledků (Očištěno Shin metodou)</div>
        </div>
        <table>
            <thead>
                <tr>
                    <th>Zápas</th>
                    <th>Optimální Tip</th>
                    <th>Kurz</th>
                    <th>Očekávané Body</th>
                    <th>Pravděpodobnost</th>
                </tr>
            </thead>
            <tbody>
"""
    
    for i, r in enumerate(reporty):
        top = r['top_tip']
        ostatni = r['ostatni_tipy']
        
        html_obsah += f"""
                <tr class="main-row" onclick="toggleDetails('details-{i}', this)">
                    <td class="match-name"><span class="toggle-icon">▼</span> {r['zapas']}</td>
                    <td><span class="tip-badge">{top['tip']}</span></td>
                    <td><b>{top['kurz']:.2f}</b></td>
                    <td class="evp-val">{top['evp']:.2f}</td>
                    <td class="sance-val">{top['sance']:.1f} %</td>
                </tr>"""

        html_obsah += f"""
                <tr id="details-{i}" class="details-row">
                    <td colspan="5" style="padding: 0;">
                        <div class="details-content">
                            <div class="details-title">Další nejlepší predikce v pořadí:</div>
                            <table class="details-table">
                                <thead>
                                    <tr>
                                        <th>Tip</th>
                                        <th>Kurz</th>
                                        <th>Očekávané Body</th>
                                        <th>Pravděpodobnost</th>
                                    </tr>
                                </thead>
                                <tbody>"""
        
        for ost in ostatni:
            html_obsah += f"""
                                    <tr>
                                        <td><span class="tip-badge tip-badge-alt">{ost['tip']}</span></td>
                                        <td>{ost['kurz']:.2f}</td>
                                        <td class="evp-val-alt">{ost['evp']:.2f}</td>
                                        <td class="sance-val">{ost['sance']:.1f} %</td>
                                    </tr>"""

        html_obsah += """
                                </tbody>
                            </table>
                        </div>
                    </td>
                </tr>"""

    html_obsah += f"""
            </tbody>
        </table>
        <div class="footer">
            Poslední aktualizace: {cas_aktualizace} | Kliknutím na zápas zobrazíte celý rozptyl
        </div>
    </div>

    <script>
        function toggleDetails(id, rowElement) {{
            var detailsRow = document.getElementById(id);
            if (detailsRow.style.display === 'table-row') {{
                detailsRow.style.display = 'none';
                rowElement.classList.remove('expanded');
            }} else {{
                detailsRow.style.display = 'table-row';
                rowElement.classList.add('expanded');
            }}
        }}
    </script>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as file:
        file.write(html_obsah)
    print("\n✅ Světlý moderní dashboard (index.html) vygenerován!")

def main():
    print("🚀 Spouštím EVP radar (Světlý design)...")
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        odkazy = ziskej_dnesni_zapasy(page)
        
        reporty = []
        for odkaz in odkazy:
            vysledek = zpracuj_detail_zapasu(page, odkaz)
            if vysledek:
                reporty.append(vysledek)
            
        browser.close()

    if reporty:
        vygeneruj_html(reporty)
    else:
        print("\n⚠️ Žádná data pro report.")

if __name__ == "__main__":
    main()