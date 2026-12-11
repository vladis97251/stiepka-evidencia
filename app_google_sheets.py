import csv
import io
import unicodedata
import urllib.request
from datetime import date, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

VERZIA = "2.0"

# ══════════════════════════════════════════════════════
# NASTAVENIA - uprav len toto!
# ══════════════════════════════════════════════════════

ROK = 2026

# „Navážanie štiepky BC a BH 2026“ – súbor je ročný, ID a GID sa menia každý rok.
SHEET_ID = "1MB041dTwz-zfGg6u3wM1XpmrS_ynDe1J"

# GID pre každý mesiac (1=január … 12=december)
SHEET_GIDS = {
    1:  "2041175941",
    2:  "996148749",
    3:  "1052948469",
    4:  "1742234642",
    5:  "1522704266",
    6:  "318756165",
    7:  "174620779",
    8:  "1714534272",
    9:  "2141494448",
    10: "953926717",
    11: "1911464342",
    12: "33776211",
}

NAZVY_MESIACOV = {
    1: "Január", 2: "Február", 3: "Marec", 4: "Apríl",
    5: "Máj", 6: "Jún", 7: "Júl", 8: "August",
    9: "September", 10: "Október", 11: "November", 12: "December"
}

# Počiatočné stavy skladu k 1.1.2026 (tony)
POCIATOCNY_STAV = {
    'BC': 955.94,
    'BH': 222.42
}

# Dodávatelia sa čítajú podľa názvov v 1. riadku hárku (od 10/2026 Worldwood namiesto
# „z Dreva HBP“). Tu sú len ich farby; nový dodávateľ dostane farbu z NAHRADNE_FARBY.
FARBY_DODAVATELOV = {
    'Bodos':       '#F77F00',
    'Worldwood':   '#06A77D',
    'Recyklácia':  '#2E86AB',
    'Jankula':     '#A23B72',
    'z Dreva HBP': '#8D99AE',
}
NAHRADNE_FARBY = ['#E9C46A', '#6A4C93', '#1B998B', '#C1666B', '#5C80BC']

# ══════════════════════════════════════════════════════

st.set_page_config(
    page_title="Evidencia štiepky | HE",
    page_icon="🌲",
    layout="wide",
    initial_sidebar_state="expanded"
)

# CSS štýly — kompatibilné s light aj dark režimom
st.markdown("""
<style>
    .main { padding-top: 1rem; }

    /* Metric karty — respektujú tému */
    .stMetric {
        border: 1px solid rgba(128,128,128,0.2);
        border-radius: 12px;
        padding: 16px !important;
    }
    .stMetric:hover {
        border-color: #2E86AB;
        box-shadow: 0 4px 12px rgba(46,134,171,0.15);
        transition: all 0.2s;
    }

    /* Veľký zostatok box — vždy biely text na modrom pozadí */
    .metric-big {
        background: linear-gradient(135deg, #2E86AB 0%, #1a5f7a 100%);
        color: white !important;
        border-radius: 12px;
        padding: 20px;
        text-align: center;
        box-shadow: 0 8px 24px rgba(46,134,171,0.3);
    }
    .metric-big h1 { color: white !important; margin: 0; font-size: 2.5rem; }
    .metric-big p  { color: rgba(255,255,255,0.85) !important; margin: 0; font-size: 0.9rem; }

    /* Status farby — fungujú v oboch režimoch */
    .status-ok  { color: #06A77D; font-weight: bold; }
    .status-warn{ color: #F7A600; font-weight: bold; }
    .status-err { color: #E53E3E; font-weight: bold; }

    /* Info box — adaptívne farby */
    .info-box {
        background: rgba(46,134,171,0.08);
        border-left: 4px solid #2E86AB;
        border-radius: 4px;
        padding: 12px 16px;
        margin: 8px 0;
    }
    .month-box {
        background: rgba(46,134,171,0.05);
        border: 1px solid rgba(128,128,128,0.2);
        border-radius: 8px;
        padding: 10px 14px;
        margin: 4px 0;
        font-size: 0.9rem;
    }
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=300)   # cache 5 minút
def nacitaj_z_google_sheets(sheet_id: str, gid: str):
    """Stiahne hárok mesiaca z Google Sheets (verejný link) ako zoznam riadkov."""
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
    try:
        with urllib.request.urlopen(url, timeout=30) as odpoved:
            text = odpoved.read().decode('utf-8-sig')
        return list(csv.reader(io.StringIO(text))), None
    except Exception as e:
        return None, str(e)


def bunka(riadok, i):
    return riadok[i].strip() if i < len(riadok) else ''


def normalizuj(text):
    """Malé písmená bez diakritiky, na porovnanie popisov („Poč. stav“, „Spolu“)."""
    t = unicodedata.normalize('NFKD', str(text or '').strip().lower())
    return ''.join(z for z in t if not unicodedata.combining(z))


def cislo(text):
    """Číslo zo slovenského zápisu (desatinná čiarka, medzery v tisícoch); inak None."""
    t = str(text or '').replace('\xa0', '').replace(' ', '').replace(',', '.').strip()
    if not t:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def datum_bunky(text):
    t = str(text or '').strip()
    for fmt in ('%m/%d/%Y', '%d.%m.%Y'):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            pass
    return None


def spracuj_sekciu(rows, kod, mesiac):
    """
    Prečíta denné dodávky a spotrebu lokality BC alebo BH z hárku mesiaca.

    V 1. riadku je stĺpec s kódom lokality (dátumy), za ním dodávatelia podľa názvu
    až po stĺpec „Spotreba“. Čítajú sa riadky od 2. po „Spolu“. Všetko pod tým
    (rozpis spotreby po skládkach, stavy, zloženie skládok) sa ignoruje, lebo aj tam
    sú v stĺpci lokality dátumy.

    Vráti (DataFrame, zoznam dodávateľov, upozornenia).
    """
    if not rows:
        raise ValueError("hárok je prázdny")
    hlavicka = [h.strip() for h in rows[0]]
    if kod not in hlavicka:
        raise ValueError(f"v 1. riadku chýba stĺpec „{kod}“ (je súbor zdieľaný cez odkaz?)")
    c0 = hlavicka.index(kod)
    try:
        c_spotreba = hlavicka.index('Spotreba', c0 + 1)
    except ValueError:
        raise ValueError(f"v 1. riadku chýba stĺpec „Spotreba“ za „{kod}“") from None
    dodavatelia = [(i, hlavicka[i]) for i in range(c0 + 1, c_spotreba) if hlavicka[i]]
    if not dodavatelia:
        raise ValueError(f"medzi „{kod}“ a „Spotreba“ nie je žiadny dodávateľ")

    zaznamy, upozornenia = [], []
    for c_riadku, riadok in enumerate(rows[1:], start=2):
        popis = bunka(riadok, c0)
        if normalizuj(popis).startswith('spolu'):
            break
        d = datum_bunky(popis)
        if d is None:
            break
        if d.year != ROK or d.month != mesiac:
            upozornenia.append(f"{kod} riadok {c_riadku}: dátum {popis} nepatrí do mesiaca – vynechaný")
            continue
        zaznam = {'Datum': d}
        for i, meno in dodavatelia + [(c_spotreba, 'Spotreba')]:
            text = bunka(riadok, i)
            hodnota = cislo(text)
            if hodnota is None and text:
                upozornenia.append(f"{kod} {d:%d.%m.}: {meno} „{text}“ nie je číslo – berie sa 0")
            zaznam[meno] = hodnota or 0.0
        zaznamy.append(zaznam)

    df = pd.DataFrame(zaznamy, columns=['Datum'] + [m for _, m in dodavatelia] + ['Spotreba'])
    return df, [m for _, m in dodavatelia], upozornenia


def pociatocny_stav_z_harku(rows, kod):
    """
    Počiatočný stav mesiaca z riadku „Počiat. stav:“ / „Poč. stav“ pod tabuľkou (len na kontrolu).

    Od 10/2026 je stav rozpísaný po skládkach pod hlavičkou „Spotreba“ (riadok 37) a sčítajú
    sa stĺpce skládok s názvom. Časť BC končí pred stĺpcom BH. Predtým je stav jediné
    číslo hneď vedľa popisu.
    """
    hlavicka = [h.strip() for h in rows[0]]
    c0 = hlavicka.index(kod)
    koniec = max(len(r) for r in rows)
    if kod == 'BC' and 'BH' in hlavicka:
        koniec = hlavicka.index('BH')

    za_spolu = False
    hlavicka_skladok = None
    for riadok in rows[1:]:
        popis = normalizuj(bunka(riadok, c0))
        if popis.startswith('spolu'):
            za_spolu = True
        elif not za_spolu:
            continue
        elif popis == 'spotreba' and hlavicka_skladok is None:
            hlavicka_skladok = riadok
        elif popis.startswith('poc'):
            if hlavicka_skladok is None:
                return cislo(bunka(riadok, c0 + 1))
            hodnoty = []
            for i in range(c0 + 1, koniec):
                nazov = bunka(hlavicka_skladok, i)
                if normalizuj(nazov) == 'spotreba':
                    break
                if nazov and cislo(bunka(riadok, i)) is not None:
                    hodnoty.append(cislo(bunka(riadok, i)))
            return round(sum(hodnoty), 2) if hodnoty else None
    return None


def nacitaj_mesiace(od_mesiaca: int, do_mesiaca: int):
    """
    Načíta a spracuje dáta pre rozsah mesiacov (vrátane oboch krajných).

    Vráti slovník {'BC': ..., 'BH': ...}, kde každá lokalita má:
      data         – spojený DataFrame (Datum, dodávatelia…, Spotreba, Prijem_celkom)
      dodavatelia  – všetci dodávatelia (najprv v poradí posledného mesiaca)
      po_mesiacoch – {mesiac: dodávatelia z hlavičky toho mesiaca}
      poc_harok    – {mesiac: počiatočný stav podľa hárku}
      upozornenia  – bunky, ktoré sa nedali prečítať
    a zoznam chýb načítania.
    """
    zbery = {kod: {'df': [], 'po_mesiacoch': {}, 'poc_harok': {}, 'upozornenia': []}
             for kod in ('BC', 'BH')}
    chyby = []

    for mesiac in range(od_mesiaca, do_mesiaca + 1):
        gid = SHEET_GIDS.get(mesiac)
        if not gid:
            continue

        rows, chyba = nacitaj_z_google_sheets(SHEET_ID, gid)
        if chyba:
            chyby.append(f"{NAZVY_MESIACOV[mesiac]}: {chyba}")
            continue

        for kod, zber in zbery.items():
            try:
                df_m, dodavatelia_m, upoz = spracuj_sekciu(rows, kod, mesiac)
            except ValueError as e:
                chyby.append(f"{NAZVY_MESIACOV[mesiac]} ({kod}): {e}")
                continue
            zber['upozornenia'] += [f"{NAZVY_MESIACOV[mesiac]}: {u}" for u in upoz]
            zber['po_mesiacoch'][mesiac] = dodavatelia_m
            zber['poc_harok'][mesiac] = pociatocny_stav_z_harku(rows, kod)
            if not df_m.empty:
                zber['df'].append(df_m)

    vysledok = {}
    for kod, zber in zbery.items():
        dodavatelia = []
        for mesiac in sorted(zber['po_mesiacoch'], reverse=True):
            dodavatelia += [d for d in zber['po_mesiacoch'][mesiac] if d not in dodavatelia]

        if zber['df']:
            data = pd.concat(zber['df'], ignore_index=True)
            data = data[['Datum'] + dodavatelia + ['Spotreba']].fillna(0.0)
            data['Prijem_celkom'] = data[dodavatelia].sum(axis=1)
            data = data.sort_values('Datum').reset_index(drop=True)
        else:
            data = pd.DataFrame()

        vysledok[kod] = {
            'data': data,
            'dodavatelia': dodavatelia,
            'po_mesiacoch': zber['po_mesiacoch'],
            'poc_harok': zber['poc_harok'],
            'upozornenia': zber['upozornenia'],
        }

    return vysledok, chyby


def farby_dodavatelov(dodavatelia):
    farby, nahradne = {}, iter(NAHRADNE_FARBY)
    for d in dodavatelia:
        farby[d] = FARBY_DODAVATELOV.get(d) or next(nahradne, '#888888')
    return farby


def dodavatelia_na_zobrazenie(filt, lok):
    """Dodávatelia z hlavičky posledného zobrazeného mesiaca + tí, čo v zobrazenom období niečo dodali."""
    if filt.empty:
        return []
    posledny = int(filt['Datum'].dt.month.max())
    aktualni = lok['po_mesiacoch'].get(posledny, [])
    return [d for d in lok['dodavatelia'] if d in aktualni or filt[d].abs().sum() > 0]


def mesiace_slovom(n):
    if n == 1:
        return "mesiac"
    if 2 <= n <= 4:
        return "mesiace"
    return "mesiacov"


def vypocitaj(data, lokalita, datum, dodavatelia_mesiaca):
    """
    Vypočíta stav skladu k danému dátumu.
    Rozdeľuje na:
      - predchádzajúce mesiace → tvoria "počiatočný stav mesiaca"
      - aktuálny mesiac (do vybraného dátumu) → príjem a spotreba mesiaca
    """
    filt = data[data['Datum'] <= pd.Timestamp(datum)]
    if filt.empty:
        return None

    mesiac = datum.month
    poc_orig = POCIATOCNY_STAV[lokalita]

    # Dáta za predchádzajúce mesiace (< aktuálny mesiac)
    predch = filt[filt['Datum'].dt.month < mesiac]
    prijem_predch = predch['Prijem_celkom'].sum() if not predch.empty else 0
    spotreba_predch = predch['Spotreba'].sum() if not predch.empty else 0

    # Počiatočný stav aktuálneho mesiaca = pôvodný + predchádzajúce mesiace
    poc_mesiac = poc_orig + prijem_predch - spotreba_predch

    # Dáta za aktuálny mesiac (do vybraného dátumu vrátane)
    aktualny = filt[filt['Datum'].dt.month == mesiac]
    prijem_mesiac = aktualny['Prijem_celkom'].sum() if not aktualny.empty else 0
    spotreba_mesiac = aktualny['Spotreba'].sum() if not aktualny.empty else 0

    zostatok = poc_mesiac + prijem_mesiac - spotreba_mesiac

    return {
        'pociatocny_orig':  poc_orig,
        'pociatocny':       poc_mesiac,
        'prijem_celkom':    prijem_mesiac,
        'prijem_dodavatelia': {d: (aktualny[d].sum() if not aktualny.empty else 0)
                               for d in dodavatelia_mesiaca},
        'spotreba_celkom':  spotreba_mesiac,
        'zostatok':         zostatok,
        'mesiac':           mesiac,
        'data_filtered':    filt
    }


def vypocitaj_mesacne_sumare(data, lokalita, do_datumu):
    """
    Vypočíta súhrn pre každý mesiac (príjem, spotreba, zostatok na konci mesiaca).
    Vracia list slovníkov.
    """
    poc = POCIATOCNY_STAV[lokalita]
    filt = data[data['Datum'] <= pd.Timestamp(do_datumu)].copy()
    if filt.empty:
        return []

    filt['Mesiac'] = filt['Datum'].dt.month
    mesiace = sorted(filt['Mesiac'].unique())

    sumare = []
    kumulativny_zostatok = poc

    for m in mesiace:
        m_data = filt[filt['Mesiac'] == m]
        prijem = m_data['Prijem_celkom'].sum()
        spotreba = m_data['Spotreba'].sum()
        kumulativny_zostatok += prijem - spotreba
        sumare.append({
            'mesiac': m,
            'nazov': NAZVY_MESIACOV[m],
            'prijem': prijem,
            'spotreba': spotreba,
            'zmena': prijem - spotreba,
            'zostatok': kumulativny_zostatok,
            'dni': len(m_data)
        })

    return sumare


def kontrola_pociatocnych_stavov(data, lokalita, poc_harok):
    """
    Porovná vypočítaný počiatočný stav každého mesiaca (1.1. + príjem − spotreba)
    s riadkom „Poč. stav“ v hárku. Vráti {mesiac: (výpočet, hárok)}.
    """
    vysledok = {}
    stav = POCIATOCNY_STAV[lokalita]
    for m in range(1, 13):
        if poc_harok.get(m) is not None:
            vysledok[m] = (round(stav, 2), poc_harok[m])
        m_data = data[data['Datum'].dt.month == m]
        stav += m_data['Prijem_celkom'].sum() - m_data['Spotreba'].sum()
    return vysledok


def sedi(vypocet, harok):
    return abs(vypocet - harok) < 0.015


def dashboard(stav, lokalita, datum, mesacne_sumare, kontrola):
    nazov = "Baňa Cigeľ" if lokalita == 'BC' else "Baňa Handlová"
    zostatok = stav['zostatok']
    mesiac_nazov = NAZVY_MESIACOV[stav['mesiac']]

    # Farebné upozornenie podľa zostatku — rôzne limity pre BC a BH
    if lokalita == 'BC':
        # BC: väčšia spotreba
        if zostatok > 300:
            stav_ikona, stav_text = "🟢", "Zásoby v poriadku"
        elif zostatok > 100:
            stav_ikona, stav_text = "🟡", "Zásoby nízke – sledujte"
        else:
            stav_ikona, stav_text = "🔴", "⚠️ KRITICKY NÍZKE ZÁSOBY"
    else:
        # BH: nižšia spotreba
        if zostatok > 100:
            stav_ikona, stav_text = "🟢", "Zásoby v poriadku"
        elif zostatok >= 50:
            stav_ikona, stav_text = "🟡", "Zásoby nízke – sledujte"
        else:
            stav_ikona, stav_text = "🔴", "⚠️ KRITICKY NÍZKE ZÁSOBY"

    st.markdown(f"## 📊 {nazov} ({lokalita}) — {datum.strftime('%d.%m.%Y')}")
    st.markdown(f"**Stav zásob:** {stav_ikona} {stav_text}")
    st.divider()

    # Zostatok veľký
    pct = (zostatok / stav['pociatocny_orig'] * 100) if stav['pociatocny_orig'] else 0
    st.markdown(f"""
    <div class="metric-big">
        <p>🎯 AKTUÁLNY ZOSTATOK NA SKLADE</p>
        <h1>{zostatok:,.2f} t</h1>
        <p>{pct:.1f} % z počiatočného stavu (1.1.{ROK})</p>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("")

    # Popis odkiaľ sa berie počiatočný stav
    if stav['mesiac'] == 1:
        poc_label = f"📦 Počiatočný stav (1.1.{ROK})"
    else:
        predch_mesiac = NAZVY_MESIACOV[stav['mesiac'] - 1]
        poc_label = f"📦 Poč. stav ({mesiac_nazov}) = koniec {predch_mesiac}"

    # 4 metriky — za aktuálny mesiac
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric(poc_label,
                  f"{stav['pociatocny']:,.2f} t")
        if stav['mesiac'] in kontrola:
            vypocet, harok = kontrola[stav['mesiac']]
            if sedi(vypocet, harok):
                st.caption("✓ Súhlasí s riadkom „Poč. stav“ v hárku.")
            else:
                st.caption(f"⚠️ Hárok uvádza {harok:,.2f} t.")
    with c2:
        st.metric(f"➕ Príjem ({mesiac_nazov})",
                  f"{stav['prijem_celkom']:,.2f} t",
                  delta=f"+{stav['prijem_celkom']:,.2f} t")
    with c3:
        st.metric(f"➖ Spotreba ({mesiac_nazov})",
                  f"{stav['spotreba_celkom']:,.2f} t",
                  delta=f"-{stav['spotreba_celkom']:,.2f} t",
                  delta_color="inverse")
    with c4:
        zmena = zostatok - stav['pociatocny']
        zmena_str = f"+{zmena:,.2f} t" if zmena >= 0 else f"{zmena:,.2f} t"
        st.metric("🏁 Konečný stav",
                  f"{zostatok:,.2f} t",
                  delta=zmena_str,
                  delta_color="normal")

    st.divider()

    # Dodávatelia — aktuálny mesiac, podľa hlavičky hárku
    st.markdown(f"### 📥 Príjem podľa dodávateľov ({mesiac_nazov})")
    prijem_dodavatelia = stav['prijem_dodavatelia']
    celk = stav['prijem_celkom'] or 1
    if prijem_dodavatelia:
        for stlpec, (meno, tony) in zip(st.columns(len(prijem_dodavatelia)), prijem_dodavatelia.items()):
            with stlpec:
                st.metric(meno, f"{tony:,.2f} t", delta=f"{tony / celk * 100:.1f} %")

    # Mesačný prehľad
    if mesacne_sumare and len(mesacne_sumare) > 1:
        st.divider()
        st.markdown("### 📅 Prehľad po mesiacoch")

        cols_header = st.columns([2, 2, 2, 2, 2])
        with cols_header[0]:
            st.markdown("**Mesiac**")
        with cols_header[1]:
            st.markdown("**Príjem [t]**")
        with cols_header[2]:
            st.markdown("**Spotreba [t]**")
        with cols_header[3]:
            st.markdown("**Zmena [t]**")
        with cols_header[4]:
            st.markdown("**Zostatok [t]**")

        for s in mesacne_sumare:
            cols_row = st.columns([2, 2, 2, 2, 2])
            zmena_prefix = "+" if s['zmena'] >= 0 else ""
            with cols_row[0]:
                st.markdown(f"**{s['nazov']}** ({s['dni']} dní)")
            with cols_row[1]:
                st.markdown(f"📦 {s['prijem']:,.2f}")
            with cols_row[2]:
                st.markdown(f"🔥 {s['spotreba']:,.2f}")
            with cols_row[3]:
                color = "#06A77D" if s['zmena'] >= 0 else "#D62246"
                st.markdown(f"<span style='color:{color};font-weight:bold'>{zmena_prefix}{s['zmena']:,.2f}</span>",
                           unsafe_allow_html=True)
            with cols_row[4]:
                st.markdown(f"**{s['zostatok']:,.2f}**")


def grafy(data, lokalita, datum, lok):
    filt = data[data['Datum'] <= pd.Timestamp(datum)].copy()
    poc = POCIATOCNY_STAV[lokalita]
    filt = filt.sort_values('Datum').reset_index(drop=True)
    filt['Kum_prijem']   = filt['Prijem_celkom'].cumsum()
    filt['Kum_spotreba'] = filt['Spotreba'].cumsum()
    filt['Zostatok']     = poc + filt['Kum_prijem'] - filt['Kum_spotreba']

    # Graf 1 – Vývoj zostatku
    fig1 = go.Figure()
    fig1.add_trace(go.Scatter(
        x=filt['Datum'], y=filt['Zostatok'],
        mode='lines+markers',
        name='Zostatok', fill='tozeroy',
        line=dict(color='#2E86AB', width=3),
        marker=dict(size=5, color='#2E86AB'),
        fillcolor='rgba(46,134,171,0.1)'
    ))
    fig1.add_hline(y=poc, line_dash='dash', line_color='#888',
                   annotation_text=f'Počiatočný stav ({poc:,.2f} t)',
                   annotation_position='top right')
    fig1.update_layout(
        title='📈 Vývoj zostatku na sklade (celé obdobie)',
        xaxis_title='Dátum', yaxis_title='Tony [t]',
        hovermode='x unified', height=420,
        plot_bgcolor='white', paper_bgcolor='white',
        xaxis=dict(showgrid=True, gridcolor='#f0f0f0'),
        yaxis=dict(showgrid=True, gridcolor='#f0f0f0')
    )
    st.plotly_chart(fig1, width="stretch")

    # Grafy 2 a 3 vedľa seba
    col1, col2 = st.columns(2)

    with col1:
        # Graf 2 – Príjem vs Spotreba
        fig2 = go.Figure()
        fig2.add_trace(go.Bar(x=filt['Datum'], y=filt['Prijem_celkom'],
                              name='Príjem', marker_color='#06A77D'))
        fig2.add_trace(go.Bar(x=filt['Datum'], y=-filt['Spotreba'],
                              name='Spotreba', marker_color='#D62246'))
        fig2.update_layout(
            title='📊 Denný príjem vs. spotreba',
            barmode='relative', height=360,
            hovermode='x unified',
            plot_bgcolor='white', paper_bgcolor='white',
            xaxis=dict(showgrid=True, gridcolor='#f0f0f0'),
            yaxis=dict(showgrid=True, gridcolor='#f0f0f0', title='Tony [t]')
        )
        st.plotly_chart(fig2, width="stretch")

    with col2:
        # Graf 3 – Koláč dodávateľov (len tí, čo v období niečo dodali)
        farby = farby_dodavatelov(lok['dodavatelia'])
        labely  = [d for d in lok['dodavatelia'] if filt[d].sum() > 0]
        hodnoty = [filt[d].sum() for d in labely]
        if labely:
            fig3 = go.Figure(data=[go.Pie(
                labels=labely, values=hodnoty, hole=0.45,
                marker=dict(colors=[farby[d] for d in labely]),
                textinfo='label+percent',
                hovertemplate='%{label}: %{value:.2f} t<extra></extra>'
            )])
            fig3.update_layout(
                title='🥧 Podiel dodávateľov',
                height=360, paper_bgcolor='white',
                showlegend=True,
                legend=dict(orientation='h', y=-0.15)
            )
            st.plotly_chart(fig3, width="stretch")
        else:
            st.info("V zobrazenom období nebola žiadna dodávka.")

    # Graf 4 – Mesačný prehľad (ak viac mesiacov)
    if filt['Datum'].dt.month.nunique() > 1:
        st.divider()
        monthly = filt.copy()
        monthly['Mesiac'] = monthly['Datum'].dt.month
        monthly_agg = monthly.groupby('Mesiac').agg(
            Prijem=('Prijem_celkom', 'sum'),
            Spotreba=('Spotreba', 'sum')
        ).reset_index()
        monthly_agg['Nazov'] = monthly_agg['Mesiac'].map(NAZVY_MESIACOV)

        fig4 = go.Figure()
        fig4.add_trace(go.Bar(
            x=monthly_agg['Nazov'], y=monthly_agg['Prijem'],
            name='Príjem', marker_color='#06A77D'
        ))
        fig4.add_trace(go.Bar(
            x=monthly_agg['Nazov'], y=monthly_agg['Spotreba'],
            name='Spotreba', marker_color='#D62246'
        ))
        fig4.update_layout(
            title='📊 Mesačný príjem vs. spotreba',
            barmode='group', height=380,
            plot_bgcolor='white', paper_bgcolor='white',
            xaxis=dict(showgrid=False, title=''),
            yaxis=dict(showgrid=True, gridcolor='#f0f0f0', title='Tony [t]')
        )
        st.plotly_chart(fig4, width="stretch")


def tabulka(data, datum, lok):
    filt = data[data['Datum'] <= pd.Timestamp(datum)].copy()
    filt = filt.sort_values('Datum').reset_index(drop=True)
    dodavatelia = dodavatelia_na_zobrazenie(filt, lok)
    filt['Datum'] = filt['Datum'].dt.strftime('%d.%m.%Y')
    filt = filt.rename(columns={'Prijem_celkom': 'Príjem spolu'})
    cols = ['Datum'] + dodavatelia + ['Príjem spolu', 'Spotreba']
    for c in cols[1:]:
        filt[c] = filt[c].apply(lambda x: f"{x:,.2f}" if x != 0 else "—")
    st.dataframe(filt[cols], width="stretch", hide_index=True, height=500)


# ══════════════════════════════════════════════════════
# HLAVNÁ LOGIKA
# ══════════════════════════════════════════════════════

# Hlavička
st.title("🌲 Evidencia skladu štiepky")
st.caption(f"Handlovská energetika · BC (Baňa Cigeľ) · BH (Baňa Handlová) · verzia {VERZIA}")

# Sidebar
with st.sidebar:
    st.markdown("## ⚙️ Nastavenia")
    st.divider()

    lokalita = st.radio(
        "🏭 Lokalita:",
        ['BC', 'BH'],
        format_func=lambda x: f"{'Baňa Cigeľ' if x=='BC' else 'Baňa Handlová'} ({x})"
    )
    st.divider()

    # Refresh tlačidlo
    if st.button("🔄 Obnoviť dáta z Google Sheets", width="stretch"):
        st.cache_data.clear()
        st.rerun()

    st.divider()
    st.markdown(f"**📊 Počiatočné stavy (1.1.{ROK})**")
    st.markdown(f"- **BC:** {POCIATOCNY_STAV['BC']:,.2f} t")
    st.markdown(f"- **BH:** {POCIATOCNY_STAV['BH']:,.2f} t")
    st.divider()
    st.caption("Dáta sa automaticky obnovujú každých 5 minút.")

# Výber dátumu — ešte pred načítaním, aby sme vedeli aký rozsah mesiacov treba
st.markdown("### 📅 Výber dátumu")

col_d, col_info = st.columns([1, 2])
with col_d:
    # Dnešný dátum orezaný na platný rozsah
    dnes = date.today()
    default_datum = max(date(ROK, 1, 1), min(dnes, date(ROK, 12, 31)))

    vybrany_datum = st.date_input(
        "📅 Zobraziť stav ku dňu:",
        value=default_datum,
        min_value=date(ROK, 1, 1),
        max_value=date(ROK, 12, 31),
        format="DD.MM.YYYY"
    )

# Zistíme, koľko mesiacov treba načítať
mesiac_vybrany = vybrany_datum.month
mesiace_na_nacitanie = list(range(1, mesiac_vybrany + 1))
pocet_mesiacov = len(mesiace_na_nacitanie)

with col_info:
    mesiace_text = ", ".join([NAZVY_MESIACOV[m] for m in mesiace_na_nacitanie])
    st.markdown(f"""
    <div class="info-box">
        📡 Načítavam dáta za: <b>{mesiace_text}</b><br>
        (od 1.1.{ROK} do {vybrany_datum.strftime('%d.%m.%Y')} = <b>{pocet_mesiacov}</b> {mesiace_slovom(pocet_mesiacov)})
    </div>
    """, unsafe_allow_html=True)

st.divider()

# Načítanie dát z Google Sheets — všetky potrebné mesiace
with st.spinner(f"📡 Načítavam dáta z Google Sheets ({pocet_mesiacov} {mesiace_slovom(pocet_mesiacov)})..."):
    lokality, chyby = nacitaj_mesiace(1, mesiac_vybrany)

if chyby:
    for ch in chyby:
        st.warning(f"⚠️ Problém s načítaním: {ch}")

if lokality['BC']['data'].empty and lokality['BH']['data'].empty:
    st.error("""
    ❌ **Nepodarilo sa načítať žiadne dáta z Google Sheets.**

    **Riešenie:**
    1. Otvorte súbor v Google Sheets
    2. Kliknite **Zdieľať** (vpravo hore)
    3. Zmeňte prístup na **„Ktokoľvek s odkazom“** → Zobrazovateľ
    4. Kliknite **Obnoviť dáta** v ľavom paneli
    """)
    st.stop()

# Vyber dáta podľa lokality
lok = lokality[lokalita]
data = lok['data']

if data.empty:
    st.warning("⚠️ Žiadne dáta pre vybranú lokalitu.")
    st.stop()

if lok['upozornenia']:
    st.warning("⚠️ **Hodnoty v hárku, ktoré sa nedali prečítať:**\n\n"
               + "\n".join(f"- {u}" for u in lok['upozornenia']))

# Obmedzenie na skutočne dostupné dáta
min_d = data['Datum'].min().date()
max_d = data['Datum'].max().date()
pohyby = data[(data['Prijem_celkom'] != 0) | (data['Spotreba'] != 0)]
posledny_pohyb = pohyby['Datum'].max().date() if not pohyby.empty else None

# Ak vybraný dátum presahuje dostupné dáta
if vybrany_datum > max_d:
    st.info(f"ℹ️ Posledný dostupný záznam je z **{max_d.strftime('%d.%m.%Y')}**. Zobrazujem stav k tomuto dátumu.")
    vybrany_datum = max_d

if vybrany_datum < min_d:
    st.warning(f"⚠️ Prvý dostupný záznam je z {min_d.strftime('%d.%m.%Y')}.")
    st.stop()

# Info o načítaných dátach
posledny_text = (f" · Posledný deň s pohybom: <b>{posledny_pohyb.strftime('%d.%m.%Y')}</b>"
                 if posledny_pohyb else "")
st.markdown(f"""
<div class="info-box">
    ✅ Dáta úspešne načítané ·
    Rozsah: <b>{min_d.strftime('%d.%m.%Y')}</b> – <b>{max_d.strftime('%d.%m.%Y')}</b> ·
    Záznamy: <b>{len(data)} dní</b> ·
    Mesiacov: <b>{data['Datum'].dt.month.nunique()}</b>{posledny_text}
</div>
""", unsafe_allow_html=True)

# Kontrola: vypočítaný počiatočný stav mesiacov oproti riadku „Poč. stav“ v hárku
kontrola = kontrola_pociatocnych_stavov(data, lokalita, lok['poc_harok'])
nesedi = [(m, v, h) for m, (v, h) in kontrola.items() if not sedi(v, h)]
if nesedi:
    st.warning(
        "⚠️ **Počiatočný stav nesúhlasí s hárkom:**\n\n"
        + "\n".join(f"- {NAZVY_MESIACOV[m]}: výpočet {v:,.2f} t, hárok {h:,.2f} t "
                    f"(rozdiel {v - h:+,.2f} t)" for m, v, h in nesedi)
        + f"\n\nVýpočet ide od stavu k 1.1.{ROK} cez všetky dodávky a spotrebu. "
          "Skontrolujte hárok alebo POCIATOCNY_STAV v aplikácii."
    )

st.divider()

# Výpočet a zobrazenie
dodavatelia_mesiaca = lok['po_mesiacoch'].get(vybrany_datum.month, lok['dodavatelia'])
stav = vypocitaj(data, lokalita, vybrany_datum, dodavatelia_mesiaca)
mesacne_sumare = vypocitaj_mesacne_sumare(data, lokalita, vybrany_datum)

if stav:
    tab1, tab2, tab3 = st.tabs(["📊 Dashboard", "📈 Grafy", "📋 Detail"])
    with tab1:
        dashboard(stav, lokalita, vybrany_datum, mesacne_sumare, kontrola)
    with tab2:
        grafy(data, lokalita, vybrany_datum, lok)
    with tab3:
        st.markdown("### 📋 Detailný prehľad pohybov")
        # Filter pre detail
        detail_mesiac = st.selectbox(
            "Filtrovať mesiac:",
            ["Všetky"] + [NAZVY_MESIACOV[m] for m in sorted(data[data['Datum'] <= pd.Timestamp(vybrany_datum)]['Datum'].dt.month.unique())]
        )
        if detail_mesiac != "Všetky":
            mesiac_num = [k for k, v in NAZVY_MESIACOV.items() if v == detail_mesiac][0]
            filtered_data = data[data['Datum'].dt.month == mesiac_num]
            tabulka(filtered_data, vybrany_datum, lok)
        else:
            tabulka(data, vybrany_datum, lok)
else:
    st.warning("⚠️ Pre vybraný dátum nie sú dáta.")
