from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Chess Titled Players", layout="wide")

# ---------------------------------------------------------------------------
# PATHS / DATABASE SETUP
# ---------------------------------------------------------------------------

# Always find files next to this one, no matter where Streamlit is launched
HERE = Path(__file__).parent
DB_PATH = str(HERE / "chess_ratings.db")
GEOJSON_PATH = str(HERE / "geoBoundaries-GBR-ADM1_simplified.geojson")
SOURCE_TABLE = "chess_ratings"

if not Path(DB_PATH).exists():
    st.error(f"Database not found at {DB_PATH}")
    st.stop()


@st.cache_data
def load_lists():
    """Which (year, rating_type) lists exist in the table, with player counts."""
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(
            f"SELECT year, rating_type, COUNT(*) FROM {SOURCE_TABLE} "
            "GROUP BY year, rating_type ORDER BY year DESC, rating_type"
        ).fetchall()
    finally:
        conn.close()


lists = load_lists()
if not lists:
    st.error("The table is empty.")
    st.stop()

# Sidebar: choose which rating list to analyse
ALL_YEARS = "All years"
years = list(dict.fromkeys(row[0] for row in lists))
# index=1 keeps the newest year as the default (index 0 is "All years")
year = st.sidebar.selectbox("Rating list year", [ALL_YEARS] + years, index=1)
if year == ALL_YEARS:
    types = list(dict.fromkeys(row[1] for row in lists))
else:
    types = [row[1] for row in lists if row[0] == year]
default_idx = next((i for i, t in enumerate(types) if "stand" in str(t).lower()), 0)
rating_type = st.sidebar.selectbox("Rating type", types, index=default_idx)
SHOW_INACTIVE = st.sidebar.checkbox("View inactive players", key="show_inactive_players")
if year == ALL_YEARS:
    st.sidebar.caption(
        "All years: each player is counted once, using their peak rating "
        "across every year."
    )

# (year, rating type, title filter, inactive players). The title filter is set
# further down, once the sidebar Title Filter has been built; None means "All".
LIST_KEY = (str(year), str(rating_type), None, SHOW_INACTIVE)

NO_TITLE = "No title"


def _lit(value) -> str:
    """Escape a value for use inside a SQL string literal."""
    return str(value).replace("'", "''")


def title_condition(selected, column: str = "title") -> str:
    """SQL condition for the Title Filter. selected=None means All (no filtering)."""
    if selected is None:
        return "1 = 1"
    parts = []
    named = [t for t in selected if t != NO_TITLE]
    if named:
        quoted = ", ".join(f"'{_lit(t)}'" for t in named)
        parts.append(f"TRIM({column}) IN ({quoted})")
    if NO_TITLE in selected:
        parts.append(f"({column} IS NULL OR TRIM({column}) = '')")
    return "(" + " OR ".join(parts) + ")"


def inactive_player_condition(include_inactive: bool) -> str:
    """Return a SQL condition that excludes inactive players unless requested."""
    if include_inactive:
        return "1 = 1"
    return "COALESCE(UPPER(TRIM(flag)), '') NOT IN ('I', 'WI')"


def make_ratings_view(conn: sqlite3.Connection) -> None:
    """Create a temp view called 'ratings' using the column names the queries expect.

    One year selected: that year's list as-is.
    All years: one row per player. SQLite takes the other columns (federation,
    title, age...) from the row holding the player's peak rating, so every
    count, mean and top-10 table counts each player once.
    """
    all_years = LIST_KEY[0] == ALL_YEARS
    rating_expr = "MAX(CAST(rating AS INTEGER))" if all_years else "rating"
    year_clause = "" if all_years else f"CAST(year AS TEXT) = '{_lit(LIST_KEY[0])}' AND "
    group_clause = "GROUP BY player_id" if all_years else ""
    conn.execute(f"""
        CREATE TEMP VIEW ratings AS
        SELECT player_id    AS "ID Number",
               name         AS Name,
               federation   AS Fed,
               sex          AS Sex,
               title        AS Tit,
               women_title  AS WTit,
               other_title  AS OTit,
               foa          AS FOA,
               {rating_expr} AS NOV22,
               games        AS Gms,
               k_factor     AS K,
               birthday     AS "B-day",
               flag         AS Flag
        FROM {SOURCE_TABLE}
        WHERE {year_clause}CAST(rating_type AS TEXT) = '{_lit(LIST_KEY[1])}'
          AND {title_condition(LIST_KEY[2])}
          AND {inactive_player_condition(LIST_KEY[3])}
        {group_clause}
    """)


# ---------------------------------------------------------------------------
# COUNTRY QUERIES
# FED_FILTER is swapped for "Fed IN (?, ?, ...)" so one country or several
# can be passed in as a list.
# ---------------------------------------------------------------------------

COUNTRY_SUMMARY = """
    SELECT COUNT(*) AS players,
           SUM(CASE WHEN CAST(NOV22 AS INTEGER) > 0 THEN 1 ELSE 0 END) AS rated,
           SUM(CASE WHEN Sex = 'F' THEN 1 ELSE 0 END) AS women,
           SUM(CASE WHEN TRIM(Tit) = 'GM' THEN 1 ELSE 0 END) AS gms,
           SUM(CASE WHEN TRIM(Tit) = 'GM' AND Sex = 'F' THEN 1 ELSE 0 END) AS women_gms,
           ROUND(AVG(CASE WHEN CAST(NOV22 AS INTEGER) > 0
                          THEN CAST(NOV22 AS INTEGER) END), 0) AS avg_rating
    FROM ratings
    WHERE FED_FILTER
"""

COUNTRY_TITLES = """
    SELECT TRIM(Tit) AS title, Sex, COUNT(*) AS players
    FROM ratings
    WHERE FED_FILTER
      AND Tit IS NOT NULL AND TRIM(Tit) <> ''
    GROUP BY TRIM(Tit), Sex
"""

COUNTRY_TOP = """
    SELECT Name, Sex, TRIM(Tit) AS Tit,
           CAST(NOV22 AS INTEGER) AS rating,
           2026 - CAST("B-day" AS INTEGER) AS age
    FROM ratings
    WHERE FED_FILTER
      AND CAST(NOV22 AS INTEGER) > 0
      EXTRA_FILTER
    ORDER BY rating DESC, Name, "ID Number"
    LIMIT 10
"""

COUNTRY_TOP_WOMEN = """
    WITH ranked AS (
        SELECT Name, Sex, TRIM(Tit) AS Tit,
               CAST(NOV22 AS INTEGER) AS rating,
               2026 - CAST("B-day" AS INTEGER) AS age,
               ROW_NUMBER() OVER (
                   ORDER BY CAST(NOV22 AS INTEGER) DESC, Name, "ID Number"
               ) AS placement
        FROM ratings
        WHERE FED_FILTER
          AND CAST(NOV22 AS INTEGER) > 0
    )
    SELECT Name, Sex, Tit, rating, age, placement
    FROM ranked
    WHERE Sex = 'F'
    ORDER BY placement
    LIMIT 10
"""

# Map queries: one row per federation, columns "fed" and "value".
# No FED_FILTER here, they cover every country at once.
MAP_METRICS = {
    "Mean rating": """
        SELECT TRIM(Fed) AS fed,
               ROUND(AVG(CAST(NOV22 AS INTEGER)), 0) AS value
        FROM ratings
        WHERE CAST(NOV22 AS INTEGER) > 0
        GROUP BY TRIM(Fed)
    """,
    "Median rating": """
        WITH ranked AS (
            SELECT TRIM(Fed) AS fed,
                   CAST(NOV22 AS INTEGER) AS rating,
                   ROW_NUMBER() OVER (
                       PARTITION BY TRIM(Fed)
                       ORDER BY CAST(NOV22 AS INTEGER)
                   ) AS rn,
                   COUNT(*) OVER (PARTITION BY TRIM(Fed)) AS n
            FROM ratings
            WHERE CAST(NOV22 AS INTEGER) > 0
        )
        SELECT fed, AVG(rating) AS value
        FROM ranked
        WHERE rn IN ((n + 1) / 2, (n + 2) / 2)
        GROUP BY fed
    """,
    "Top rating": """
        SELECT TRIM(Fed) AS fed,
               MAX(CAST(NOV22 AS INTEGER)) AS value
        FROM ratings
        WHERE CAST(NOV22 AS INTEGER) > 0
        GROUP BY TRIM(Fed)
    """,
    "Percent male": """
        SELECT TRIM(Fed) AS fed,
               ROUND(100.0 * SUM(CASE WHEN Sex = 'M' THEN 1 ELSE 0 END)
                     / COUNT(*), 1) AS value
        FROM ratings
        GROUP BY TRIM(Fed)
    """,
    "Number of players": """
        SELECT TRIM(Fed) AS fed, COUNT(*) AS value
        FROM ratings
        GROUP BY TRIM(Fed)
    """,
}

RDYLGN = "RdYlGn"
PINK_BLUE = [[0, "#ff8fc4"], [1, "#2b6cff"]]  # low % male = pink, high = blue

MAP_COLORSCALES = {
    "Mean rating": RDYLGN,
    "Median rating": RDYLGN,
    "Top rating": RDYLGN,
    "Percent male": PINK_BLUE,
    "Number of players": RDYLGN,
}

# Fixed (min, max) per metric. None = let Plotly choose from the data.
MAP_RANGES = {
    "Mean rating": (None, None),
    "Median rating": (None, None),
    "Top rating": (None, None),
    "Percent male": (0, 100),
    "Number of players": (None, None),
}


@st.cache_data
def _run_cached(sql: str, params: tuple, list_key: tuple) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        make_ratings_view(conn)
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def run_query(sql: str, params: tuple = ()) -> pd.DataFrame:
    return _run_cached(sql, params, LIST_KEY)


@st.cache_data
def _run_raw(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Query the real table directly (the 'ratings' view only holds one year)."""
    conn = sqlite3.connect(DB_PATH)
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


@st.cache_data
def country_player_count_history(
    fide_code: str, rtype: str, title_filter, include_inactive: bool
) -> pd.DataFrame:
    """Get the distinct player count for one federation in each year."""
    sql = f"""
        SELECT CAST(year AS INTEGER) AS year,
               COUNT(DISTINCT player_id) AS number_of_players,
               ROUND(
                   100.0 * COUNT(DISTINCT CASE WHEN sex = 'M' THEN player_id END)
                   / COUNT(DISTINCT player_id),
                   1
               ) AS percent_male
        FROM {SOURCE_TABLE}
        WHERE federation = ?
          AND CAST(rating_type AS TEXT) = ?
          AND {title_condition(title_filter)}
          AND {inactive_player_condition(include_inactive)}
        GROUP BY year
        ORDER BY year
    """
    return _run_raw(sql, (fide_code, rtype))


def top10_rating_comparison(
    rtype: str, selected_year, title_filter, include_inactive: bool
) -> pd.DataFrame:
    """Get each federation's yearly top-10 average rating by sex."""
    year_filter = ""
    params = (rtype,)
    if selected_year != ALL_YEARS:
        year_filter = "AND CAST(year AS INTEGER) = ?"
        params = (rtype, int(selected_year))
    sql = f"""
        WITH ranked_players AS (
            SELECT TRIM(federation) AS fed,
                   CAST(year AS INTEGER) AS year,
                   sex,
                   CAST(rating AS INTEGER) AS rating,
                   ROW_NUMBER() OVER (
                       PARTITION BY TRIM(federation), CAST(year AS INTEGER), sex
                       ORDER BY CAST(rating AS INTEGER) DESC, name, player_id
                   ) AS gender_rank
            FROM {SOURCE_TABLE}
            WHERE CAST(rating_type AS TEXT) = ?
              AND CAST(rating AS INTEGER) > 0
              AND sex IN ('M', 'F')
              AND federation IS NOT NULL
              AND TRIM(federation) <> ''
              {year_filter}
              AND {title_condition(title_filter)}
              AND {inactive_player_condition(include_inactive)}
        ),
        yearly_top10 AS (
            SELECT fed,
                   year,
                   AVG(CASE WHEN sex = 'M' AND gender_rank <= 10
                            THEN rating END) AS men_avg,
                   AVG(CASE WHEN sex = 'F' AND gender_rank <= 10
                            THEN rating END) AS women_avg
            FROM ranked_players
            GROUP BY fed, year
        )
        SELECT year,
               fed,
               ROUND(men_avg, 1) AS men_avg,
               ROUND(women_avg, 1) AS women_avg
        FROM yearly_top10
        WHERE men_avg IS NOT NULL AND women_avg IS NOT NULL
        ORDER BY year, fed
    """
    return _run_raw(sql, params)


def country_query(template: str, feds: list[str], extra_filter: str = "") -> pd.DataFrame:
    placeholders = ",".join("?" for _ in feds)
    sql = template.replace("FED_FILTER", f"Fed IN ({placeholders})")
    sql = sql.replace("EXTRA_FILTER", extra_filter)
    return run_query(sql, tuple(feds))


def get_fed_codes(fide_code: str) -> list[str]:
    """Map the selected map/dropdown code to the FIDE federation codes to query.

    England, Scotland and Wales are separate shapes on the map (each with its
    own FIDE code), so every selection maps to exactly one federation.
    """
    return [fide_code]


# ---------------------------------------------------------------------------
# MAP PROCESSING
# ---------------------------------------------------------------------------

countries = {
    "AFG": {"name": "Afghanistan", "iso": "AFG"},
    "AHO": {"name": "Netherlands Antilles", "iso": None},  # dissolved 2010
    "ALB": {"name": "Albania", "iso": "ALB"},
    "ALG": {"name": "Algeria", "iso": "DZA"},
    "AND": {"name": "Andorra", "iso": "AND"},
    "ANG": {"name": "Angola", "iso": "AGO"},
    "ANT": {"name": "Antigua and Barbuda", "iso": "ATG"},
    "ARG": {"name": "Argentina", "iso": "ARG"},
    "ARM": {"name": "Armenia", "iso": "ARM"},
    "ARU": {"name": "Aruba", "iso": "ABW"},
    "AUS": {"name": "Australia", "iso": "AUS"},
    "AUT": {"name": "Austria", "iso": "AUT"},
    "AZE": {"name": "Azerbaijan", "iso": "AZE"},
    "BAH": {"name": "Bahamas", "iso": "BHS"},
    "BAN": {"name": "Bangladesh", "iso": "BGD"},
    "BAR": {"name": "Barbados", "iso": "BRB"},
    "BDI": {"name": "Burundi", "iso": "BDI"},
    "BEL": {"name": "Belgium", "iso": "BEL"},
    "BER": {"name": "Bermuda", "iso": "BMU"},
    "BHU": {"name": "Bhutan", "iso": "BTN"},
    "BIH": {"name": "Bosnia and Herzegovina", "iso": "BIH"},
    "BLR": {"name": "Belarus", "iso": "BLR"},
    "BOL": {"name": "Bolivia", "iso": "BOL"},
    "BOT": {"name": "Botswana", "iso": "BWA"},
    "BRA": {"name": "Brazil", "iso": "BRA"},
    "BRN": {"name": "Bahrain", "iso": "BHR"},
    "BRU": {"name": "Brunei", "iso": "BRN"},
    "BUL": {"name": "Bulgaria", "iso": "BGR"},
    "CAF": {"name": "Central African Republic", "iso": "CAF"},
    "CAM": {"name": "Cambodia", "iso": "KHM"},
    "CAN": {"name": "Canada", "iso": "CAN"},
    "CAY": {"name": "Cayman Islands", "iso": "CYM"},
    "CGO": {"name": "Congo", "iso": "COG"},
    "CHA": {"name": "Chad", "iso": "TCD"},
    "CHI": {"name": "Chile", "iso": "CHL"},
    "CHN": {"name": "China", "iso": "CHN"},
    "CIV": {"name": "Côte d'Ivoire", "iso": "CIV"},
    "CMR": {"name": "Cameroon", "iso": "CMR"},
    "COD": {"name": "DR Congo", "iso": "COD"},
    "COL": {"name": "Colombia", "iso": "COL"},
    "CPV": {"name": "Cape Verde", "iso": "CPV"},
    "CRC": {"name": "Costa Rica", "iso": "CRI"},
    "CRO": {"name": "Croatia", "iso": "HRV"},
    "CUB": {"name": "Cuba", "iso": "CUB"},
    "CUR": {"name": "Curaçao", "iso": "CUW"},
    "CYP": {"name": "Cyprus", "iso": "CYP"},
    "CZE": {"name": "Czech Republic", "iso": "CZE"},
    "DEN": {"name": "Denmark", "iso": "DNK"},
    "DJI": {"name": "Djibouti", "iso": "DJI"},
    "DMA": {"name": "Dominica", "iso": "DMA"},
    "DOM": {"name": "Dominican Republic", "iso": "DOM"},
    "ECU": {"name": "Ecuador", "iso": "ECU"},
    "EGY": {"name": "Egypt", "iso": "EGY"},
    "ENG": {"name": "England", "iso": "GBR"},  # no ISO code of its own
    "ERI": {"name": "Eritrea", "iso": "ERI"},
    "ESA": {"name": "El Salvador", "iso": "SLV"},
    "ESP": {"name": "Spain", "iso": "ESP"},
    "EST": {"name": "Estonia", "iso": "EST"},
    "ETH": {"name": "Ethiopia", "iso": "ETH"},
    "FAI": {"name": "Faroe Islands", "iso": "FRO"},
    "FID": {"name": "FIDE (no federation)", "iso": None},
    "FIJ": {"name": "Fiji", "iso": "FJI"},
    "FIN": {"name": "Finland", "iso": "FIN"},
    "FRA": {"name": "France", "iso": "FRA"},
    "GAB": {"name": "Gabon", "iso": "GAB"},
    "GAM": {"name": "Gambia", "iso": "GMB"},
    "GCI": {"name": "Guernsey", "iso": "GGY"},
    "GEO": {"name": "Georgia", "iso": "GEO"},
    "GEQ": {"name": "Equatorial Guinea", "iso": "GNQ"},
    "GER": {"name": "Germany", "iso": "DEU"},
    "GHA": {"name": "Ghana", "iso": "GHA"},
    "GRE": {"name": "Greece", "iso": "GRC"},
    "GRL": {"name": "Greenland", "iso": "GRL"},
    "GUA": {"name": "Guatemala", "iso": "GTM"},
    "GUI": {"name": "Guinea", "iso": "GIN"},
    "GUM": {"name": "Guam", "iso": "GUM"},
    "GUY": {"name": "Guyana", "iso": "GUY"},
    "HAI": {"name": "Haiti", "iso": "HTI"},
    "HKG": {"name": "Hong Kong", "iso": "HKG"},
    "HON": {"name": "Honduras", "iso": "HND"},
    "HUN": {"name": "Hungary", "iso": "HUN"},
    "INA": {"name": "Indonesia", "iso": "IDN"},
    "IND": {"name": "India", "iso": "IND"},
    "IOM": {"name": "Isle of Man", "iso": "IMN"},
    "IRI": {"name": "Iran", "iso": "IRN"},
    "IRL": {"name": "Ireland", "iso": "IRL"},
    "IRQ": {"name": "Iraq", "iso": "IRQ"},
    "ISL": {"name": "Iceland", "iso": "ISL"},
    "ISR": {"name": "Israel", "iso": "ISR"},
    "ISV": {"name": "US Virgin Islands", "iso": "VIR"},
    "ITA": {"name": "Italy", "iso": "ITA"},
    "IVB": {"name": "British Virgin Islands", "iso": "VGB"},
    "JAM": {"name": "Jamaica", "iso": "JAM"},
    "JCI": {"name": "Jersey", "iso": "JEY"},
    "JOR": {"name": "Jordan", "iso": "JOR"},
    "JPN": {"name": "Japan", "iso": "JPN"},
    "KAZ": {"name": "Kazakhstan", "iso": "KAZ"},
    "KEN": {"name": "Kenya", "iso": "KEN"},
    "KGZ": {"name": "Kyrgyzstan", "iso": "KGZ"},
    "KOR": {"name": "South Korea", "iso": "KOR"},
    "KOS": {"name": "Kosovo", "iso": "XKX"},  # user-assigned code, see notes
    "KSA": {"name": "Saudi Arabia", "iso": "SAU"},
    "KUW": {"name": "Kuwait", "iso": "KWT"},
    "LAO": {"name": "Laos", "iso": "LAO"},
    "LAT": {"name": "Latvia", "iso": "LVA"},
    "LBA": {"name": "Libya", "iso": "LBY"},
    "LBN": {"name": "Lebanon", "iso": "LBN"},
    "LBR": {"name": "Liberia", "iso": "LBR"},
    "LCA": {"name": "Saint Lucia", "iso": "LCA"},
    "LES": {"name": "Lesotho", "iso": "LSO"},
    "LIE": {"name": "Liechtenstein", "iso": "LIE"},
    "LTU": {"name": "Lithuania", "iso": "LTU"},
    "LUX": {"name": "Luxembourg", "iso": "LUX"},
    "MAC": {"name": "Macau", "iso": "MAC"},
    "MAD": {"name": "Madagascar", "iso": "MDG"},
    "MAR": {"name": "Morocco", "iso": "MAR"},
    "MAS": {"name": "Malaysia", "iso": "MYS"},
    "MAW": {"name": "Malawi", "iso": "MWI"},
    "MDA": {"name": "Moldova", "iso": "MDA"},
    "MDV": {"name": "Maldives", "iso": "MDV"},
    "MEX": {"name": "Mexico", "iso": "MEX"},
    "MGL": {"name": "Mongolia", "iso": "MNG"},
    "MKD": {"name": "North Macedonia", "iso": "MKD"},
    "MLI": {"name": "Mali", "iso": "MLI"},
    "MLT": {"name": "Malta", "iso": "MLT"},
    "MNC": {"name": "Monaco", "iso": "MCO"},
    "MNE": {"name": "Montenegro", "iso": "MNE"},
    "MOZ": {"name": "Mozambique", "iso": "MOZ"},
    "MRI": {"name": "Mauritius", "iso": "MUS"},
    "MTN": {"name": "Mauritania", "iso": "MRT"},
    "MYA": {"name": "Myanmar", "iso": "MMR"},
    "NAM": {"name": "Namibia", "iso": "NAM"},
    "NCA": {"name": "Nicaragua", "iso": "NIC"},
    "NCL": {"name": "New Caledonia", "iso": "NCL"},
    "NED": {"name": "Netherlands", "iso": "NLD"},
    "NEP": {"name": "Nepal", "iso": "NPL"},
    "NGR": {"name": "Nigeria", "iso": "NGA"},
    "NIG": {"name": "Niger", "iso": "NER"},
    "NON": {"name": "No federation", "iso": None},
    "NOR": {"name": "Norway", "iso": "NOR"},
    "NRU": {"name": "Nauru", "iso": "NRU"},
    "NZL": {"name": "New Zealand", "iso": "NZL"},
    "OMA": {"name": "Oman", "iso": "OMN"},
    "PAK": {"name": "Pakistan", "iso": "PAK"},
    "PAN": {"name": "Panama", "iso": "PAN"},
    "PAR": {"name": "Paraguay", "iso": "PRY"},
    "PER": {"name": "Peru", "iso": "PER"},
    "PHI": {"name": "Philippines", "iso": "PHL"},
    "PLE": {"name": "Palestine", "iso": "PSE"},
    "PLW": {"name": "Palau", "iso": "PLW"},
    "PNG": {"name": "Papua New Guinea", "iso": "PNG"},
    "POL": {"name": "Poland", "iso": "POL"},
    "POR": {"name": "Portugal", "iso": "PRT"},
    "PUR": {"name": "Puerto Rico", "iso": "PRI"},
    "QAT": {"name": "Qatar", "iso": "QAT"},
    "ROU": {"name": "Romania", "iso": "ROU"},
    "RSA": {"name": "South Africa", "iso": "ZAF"},
    "RUS": {"name": "Russia", "iso": "RUS"},
    "RWA": {"name": "Rwanda", "iso": "RWA"},
    "SCO": {"name": "Scotland", "iso": "GBR"},  # no ISO code of its own
    "SEN": {"name": "Senegal", "iso": "SEN"},
    "SEY": {"name": "Seychelles", "iso": "SYC"},
    "SGP": {"name": "Singapore", "iso": "SGP"},
    "SKN": {"name": "Saint Kitts and Nevis", "iso": "KNA"},
    "SLE": {"name": "Sierra Leone", "iso": "SLE"},
    "SLO": {"name": "Slovenia", "iso": "SVN"},
    "SMR": {"name": "San Marino", "iso": "SMR"},
    "SOM": {"name": "Somalia", "iso": "SOM"},
    "SRB": {"name": "Serbia", "iso": "SRB"},
    "SRI": {"name": "Sri Lanka", "iso": "LKA"},
    "SSD": {"name": "South Sudan", "iso": "SSD"},
    "STP": {"name": "São Tomé and Príncipe", "iso": "STP"},
    "SUD": {"name": "Sudan", "iso": "SDN"},
    "SUI": {"name": "Switzerland", "iso": "CHE"},
    "SUR": {"name": "Suriname", "iso": "SUR"},
    "SVK": {"name": "Slovakia", "iso": "SVK"},
    "SWE": {"name": "Sweden", "iso": "SWE"},
    "SWZ": {"name": "Eswatini", "iso": "SWZ"},
    "SYR": {"name": "Syria", "iso": "SYR"},
    "TAN": {"name": "Tanzania", "iso": "TZA"},
    "TGA": {"name": "Tonga", "iso": "TON"},
    "THA": {"name": "Thailand", "iso": "THA"},
    "TJK": {"name": "Tajikistan", "iso": "TJK"},
    "TKM": {"name": "Turkmenistan", "iso": "TKM"},
    "TLS": {"name": "Timor-Leste", "iso": "TLS"},
    "TOG": {"name": "Togo", "iso": "TGO"},
    "TPE": {"name": "Chinese Taipei", "iso": "TWN"},
    "TTO": {"name": "Trinidad and Tobago", "iso": "TTO"},
    "TUN": {"name": "Tunisia", "iso": "TUN"},
    "TUR": {"name": "Turkey", "iso": "TUR"},
    "UAE": {"name": "United Arab Emirates", "iso": "ARE"},
    "UGA": {"name": "Uganda", "iso": "UGA"},
    "UKR": {"name": "Ukraine", "iso": "UKR"},
    "URU": {"name": "Uruguay", "iso": "URY"},
    "USA": {"name": "United States", "iso": "USA"},
    "UZB": {"name": "Uzbekistan", "iso": "UZB"},
    "VAN": {"name": "Vanuatu", "iso": "VUT"},
    "VEN": {"name": "Venezuela", "iso": "VEN"},
    "VIE": {"name": "Vietnam", "iso": "VNM"},
    "VIN": {"name": "Saint Vincent and the Grenadines", "iso": "VCT"},
    "WLS": {"name": "Wales", "iso": "GBR"},  # no ISO code of its own
    "YEM": {"name": "Yemen", "iso": "YEM"},
    "ZAM": {"name": "Zambia", "iso": "ZMB"},
    "ZIM": {"name": "Zimbabwe", "iso": "ZWE"},
}

# GeoJSON shapeName -> FIDE code
UK_NATIONS = [
    ("England", "ENG"),
    ("Scotland", "SCO"),
    ("Wales", "WLS"),
]

if "fide_code" not in st.session_state:
    st.session_state.fide_code = "USA"


def _ring_area(ring):
    # Signed area via the shoelace formula: > 0 means counter-clockwise
    return sum(
        ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
        for i in range(len(ring) - 1)
    ) / 2


def _rewind_polygon(rings):
    # Plotly/d3 wants the outer ring clockwise and any holes counter-clockwise
    fixed = []
    for i, ring in enumerate(rings):
        is_ccw = _ring_area(ring) > 0
        want_ccw = i > 0  # holes CCW, outer ring CW
        fixed.append(ring if is_ccw == want_ccw else ring[::-1])
    return fixed


def rewind_geojson(geojson):
    for feature in geojson["features"]:
        geom = feature["geometry"]
        if geom["type"] == "Polygon":
            geom["coordinates"] = _rewind_polygon(geom["coordinates"])
        elif geom["type"] == "MultiPolygon":
            geom["coordinates"] = [_rewind_polygon(p) for p in geom["coordinates"]]
    return geojson


@st.cache_data
def build_figure(values=None, colorscale="YlOrRd", colorbar_title="Value",
                 show_colorbar=True, zmin=None, zmax=None):
    """values: {FIDE code: number}. Countries missing from it are drawn gray."""
    values = values or {}

    with open(GEOJSON_PATH, encoding="utf-8") as f:
        uk_geojson = rewind_geojson(json.load(f))

    selected = dict(marker=dict(opacity=1))
    unselected = dict(marker=dict(opacity=0.35))
    gray = [[0, "#d9d9d9"], [1, "#d9d9d9"]]

    # Two layers: world countries by ISO code, UK nations by GeoJSON name.
    # Each layer is (location ids, display names, FIDE codes, extra kwargs)
    world = [(c, i) for c, i in countries.items() if i["iso"] not in (None, "GBR")]
    layers = [
        (
            [i["iso"] for _, i in world],
            [i["name"] for _, i in world],
            [c for c, _ in world],
            {},
        ),
        (
            [name for name, _ in UK_NATIONS],
            [name for name, _ in UK_NATIONS],
            [code for _, code in UK_NATIONS],
            dict(geojson=uk_geojson, featureidkey="properties.shapeName"),
        ),
    ]

    fig = go.Figure()
    for locs, names, codes, extra in layers:
        # Split into countries with a value (heat trace) and without (gray trace)
        has = [i for i, c in enumerate(codes) if c in values]
        no = [i for i in range(len(codes)) if i not in has]

        def pick(seq, idx):
            return [seq[i] for i in idx]

        if no:
            fig.add_trace(go.Choropleth(
                locations=pick(locs, no),
                z=[1] * len(no),
                text=pick(names, no),
                customdata=[[codes[i]] for i in no],
                hovertemplate="%{text}<br>No data<extra></extra>",
                colorscale=gray,
                showscale=False,
                selected=selected,
                unselected=unselected,
                **extra,
            ))
        if has:
            fig.add_trace(go.Choropleth(
                locations=pick(locs, has),
                z=[values[codes[i]] for i in has],
                text=pick(names, has),
                customdata=[[codes[i]] for i in has],
                hovertemplate="%{text}<br>" + colorbar_title + ": %{z}<extra></extra>",
                coloraxis="coloraxis",  # shared scale across both layers
                selected=selected,
                unselected=unselected,
                **extra,
            ))

    fig.update_geos(projection_type="cylindrical stereographic", uirevision="keep")
    fig.update_layout(
        coloraxis=dict(
            colorscale=colorscale,
            colorbar=dict(title=colorbar_title),
            showscale=show_colorbar,
            cmin=zmin,  # None = auto range
            cmax=zmax,
        ),
        uirevision="keep",
        margin=dict(l=0, r=0, t=0, b=0),
    )
    return fig


def handle_map_click():
    # Runs before the script reruns, so it can safely update the selectbox's state
    points = st.session_state.country_map["selection"]["points"]
    if points:
        clicked = points[0]["customdata"][0]
        st.session_state.fide_code = clicked


# ---------------------------------------------------------------------------
# PAGE
# ---------------------------------------------------------------------------

st.title("Chess Titled Players")

# Sidebar selector that only affects the heat map
map_metric = st.sidebar.selectbox("Map shows", list(MAP_METRICS))


# ---- Title Filter (sidebar): filters the map and every chart/table ----
@st.cache_data
def load_titles() -> list[str]:
    conn = sqlite3.connect(DB_PATH)
    try:
        rows = conn.execute(
            f"SELECT DISTINCT TRIM(title) FROM {SOURCE_TABLE} "
            "WHERE title IS NOT NULL AND TRIM(title) <> ''"
        ).fetchall()
    finally:
        conn.close()
    found = {r[0] for r in rows} - {"WH"}  # WH is not offered as a filter option
    preferred = [t for t in ("GM", "IM", "FM", "CM") if t in found]
    return preferred + sorted(found - set(preferred))


TITLE_OPTIONS = load_titles()

st.session_state.setdefault("title_all", True)
for t in TITLE_OPTIONS:
    st.session_state.setdefault(f"title_{t}", False)


def _on_all_change():
    if st.session_state.title_all:
        for t in TITLE_OPTIONS:  # checking All clears the individual titles
            st.session_state[f"title_{t}"] = False
    else:
        st.session_state.title_all = True  # All can't be unchecked by itself


def _on_title_change():
    # Any title checked -> All off. No titles checked -> back to All.
    st.session_state.title_all = not any(
        st.session_state[f"title_{t}"] for t in TITLE_OPTIONS
    )


with st.sidebar.expander("Title Filter", expanded=True):
    st.checkbox("All", key="title_all", on_change=_on_all_change)
    for t in TITLE_OPTIONS:
        st.checkbox(t, key=f"title_{t}", on_change=_on_title_change)

if st.session_state.title_all:
    TITLE_FILTER = None  # None = no filtering
else:
    TITLE_FILTER = tuple(t for t in TITLE_OPTIONS if st.session_state[f"title_{t}"])

# Include the filters in the cache key so results refresh when they change.
LIST_KEY = (str(year), str(rating_type), TITLE_FILTER, SHOW_INACTIVE)

map_df = run_query(MAP_METRICS[map_metric])
map_values = dict(zip(map_df["fed"], map_df["value"]))

zmin, zmax = MAP_RANGES[map_metric]

st.plotly_chart(
    build_figure(
        map_values,
        colorscale=MAP_COLORSCALES[map_metric],
        colorbar_title=map_metric,
        zmin=zmin,
        zmax=zmax,
    ),
    key="country_map",
    on_select=handle_map_click,
    selection_mode="points",
)

st.header("Men's vs. women's average top 10 ratings by country")
if year == ALL_YEARS:
    st.info("Select a specific year in the sidebar to view this scatterplot.")
else:
    st.caption(
        f"Each point is a federation. The top 10 rated men and women are "
        f"averaged independently for {year}."
    )
top10_comparison = top10_rating_comparison(
    str(rating_type), year, TITLE_FILTER, SHOW_INACTIVE
)
if top10_comparison.empty and year != ALL_YEARS:
    st.info("No countries have rated players in both categories for these filters.")
elif not top10_comparison.empty:
    top10_comparison["country"] = top10_comparison["fed"].map(
        lambda fed: countries.get(fed, {}).get("name", fed)
    )

    def show_year_scatter(year_value, year_data: pd.DataFrame) -> None:
        fig = px.scatter(
            year_data,
            x="men_avg",
            y="women_avg",
            hover_name="country",
            hover_data={"fed": True, "men_avg": ":.1f", "women_avg": ":.1f"},
            title=f"{rating_type} {year_value}",
            labels={
                "men_avg": "Average men's top 10 rating",
                "women_avg": "Average women's top 10 rating",
                "fed": "Federation",
            },
        )
        x_values = year_data["men_avg"].tolist()
        y_values = year_data["women_avg"].tolist()
        reference_min = max(min(x_values), min(y_values))
        reference_max = min(max(x_values), max(y_values))
        if reference_min < reference_max:
            fig.add_trace(
                go.Scatter(
                    x=[reference_min, reference_max],
                    y=[reference_min, reference_max],
                    mode="lines",
                    name="Expected relationship (y = x)",
                    line=dict(color="#888888", dash="dot"),
                    hoverinfo="skip",
                )
            )
        x_mean = sum(x_values) / len(x_values)
        y_mean = sum(y_values) / len(y_values)
        x_variation = sum((value - x_mean) ** 2 for value in x_values)
        if len(x_values) >= 2 and x_variation > 0:
            slope = sum(
                (x - x_mean) * (y - y_mean)
                for x, y in zip(x_values, y_values)
            ) / x_variation
            intercept = y_mean - slope * x_mean
            line_x = [min(x_values), max(x_values)]
            line_y = [slope * x + intercept for x in line_x]
            fig.add_trace(
                go.Scatter(
                    x=line_x,
                    y=line_y,
                    mode="lines",
                    name=f"Slope: {slope:.3f}, intercept: {intercept:.1f}",
                    line=dict(color="#333333", dash="dash"),
                    hoverinfo="skip",
                )
            )
        else:
            st.info(
                f"A best-fit line for {year_value} requires at least two "
                "countries with different men's averages."
            )
        st.plotly_chart(
            fig, key=f"top10_gender_rating_comparison_{year_value}"
        )

    if year != ALL_YEARS:
        show_year_scatter(
            top10_comparison.iloc[0]["year"], top10_comparison
        )

st.selectbox(
    "Or pick from a list",
    options=sorted(countries, key=lambda c: countries[c]["name"]),
    format_func=lambda code: countries[code]["name"],
    key="fide_code",
)

fide_code = st.session_state.fide_code
feds = get_fed_codes(fide_code)
st.subheader(countries[fide_code]["name"])

summary = country_query(COUNTRY_SUMMARY, feds).iloc[0]

if summary["players"] == 0:
    st.info("No players registered for this federation in the dataset.")
else:
    if summary["players"] < 50:
        st.caption(
            f"Only {int(summary['players'])} players here, so the numbers "
            "below are small. Read them with care."
        )

    c1, c2, c3 = st.columns(3)
    c1.metric("Players", f"{int(summary['players']):,}")
    c2.metric("Grandmasters", int(summary["gms"]))
    c3.metric(
        "Avg rating",
        "n/a" if pd.isna(summary["avg_rating"]) else int(summary["avg_rating"]),
    )

    player_count_history = country_player_count_history(
        fide_code, str(rating_type), TITLE_FILTER, SHOW_INACTIVE
    )
    if not player_count_history.empty:
        fig = px.line(
            player_count_history,
            x="year",
            y="number_of_players",
            markers=True,
            title=f"{countries[fide_code]['name']}: Number of Players Over Time",
        )
        fig.update_xaxes(title="Year")
        fig.update_yaxes(title="Number of Players")
        st.plotly_chart(fig, key="country_player_count_history")

        fig = px.line(
            player_count_history,
            x="year",
            y="percent_male",
            markers=True,
            title=f"{countries[fide_code]['name']}: Percent Male Over Time",
        )
        fig.update_xaxes(title="Year")
        fig.update_yaxes(title="Percent Male", range=[0, 100], ticksuffix="%")
        st.plotly_chart(fig, key="country_percent_male_history")

    titles = country_query(COUNTRY_TITLES, feds)
    if not titles.empty:
        st.plotly_chart(
            px.bar(titles, x="title", y="players", color="Sex",
                   barmode="group", title="Titled players by sex",
                   color_discrete_map={"F": "#EFA6F5", "M": "#2453EE"},
                   category_orders={
                       "Sex": ["F", "M"],
                       "title": ["CM", "FM", "IM", "GM", "WCM", "WFM", "WIM", "WGM"],
                   }),
            key="chart_titles",
        )

    left, right = st.columns(2)
    with left:
        st.markdown("**Top 10 overall**")
        st.dataframe(country_query(COUNTRY_TOP, feds), hide_index=True)
    with right:
        st.markdown("**Top 10 women**")
        st.dataframe(
            country_query(COUNTRY_TOP_WOMEN, feds),
            hide_index=True,
        )

# ---------------------------------------------------------------------------
# PLAYER RATING HISTORY
# ---------------------------------------------------------------------------

HISTORY_START, HISTORY_END = 2016, 2026  # fixed x-axis range for the charts


def search_players(text: str, rtype: str) -> pd.DataFrame:
    terms = text.split()
    where = " AND ".join("name LIKE ?" for _ in terms)
    sql = f"""
        SELECT player_id, name, federation, MAX(year) AS last_year
        FROM {SOURCE_TABLE}
        WHERE CAST(rating_type AS TEXT) = ?
          AND {inactive_player_condition(SHOW_INACTIVE)}
          AND {where}
        GROUP BY player_id
        ORDER BY last_year DESC, name
        LIMIT 25
    """
    return _run_raw(sql, (rtype, *[f"%{t}%" for t in terms]))


def rating_history(player_id, rtype: str, title_filter) -> pd.DataFrame:
    sql = f"""
        SELECT CAST(year AS INTEGER) AS year,
               MAX(CAST(rating AS INTEGER)) AS rating
        FROM {SOURCE_TABLE}
        WHERE player_id = ? AND CAST(rating_type AS TEXT) = ?
          AND CAST(rating AS INTEGER) > 0
          AND {title_condition(title_filter)}
          AND {inactive_player_condition(SHOW_INACTIVE)}
        GROUP BY year
        ORDER BY year
    """
    return _run_raw(sql, (player_id, rtype))


st.divider()
st.header("Player rating history")

search_text = st.text_input("Search for a player")

words = search_text.split()
if len(words) < 2:
    st.info("Enter a player's first and last name.")
else:
    matches = search_players(search_text.strip(), str(rating_type))

    if matches.empty:
        st.warning("No players found with that name.")
    else:
        # Prefer an exact name match (same words, any order, commas ignored)
        wanted = sorted(w.lower().strip(",") for w in words)
        exact = matches[matches["name"].apply(
            lambda n: sorted(str(n).lower().replace(",", " ").split()) == wanted
        )]

        if len(exact) == 1:
            chosen = exact.iloc[0]
        elif len(matches) == 1:
            chosen = matches.iloc[0]
        else:
            chosen = None

        if chosen is None:
            st.warning("More than one player matches. Enter the full first and last name.")
            st.caption("Matches: " + "; ".join(
                f"{row.name} ({row.federation})" for row in matches.head(5).itertuples()
            ))
        else:
            player_id = chosen["player_id"]
            if hasattr(player_id, "item"):  # numpy number -> plain Python number for SQLite
                player_id = player_id.item()

            player_hist = rating_history(player_id, str(rating_type), TITLE_FILTER)
            if player_hist.empty:
                st.info(
                    "This player has no rated results for this rating type "
                    "(and the selected titles)."
                )
            else:
                fig = px.line(
                    player_hist, x="year", y="rating", markers=True,
                    title=f"{chosen['name']}: {rating_type} rating by year",
                )
                fig.update_xaxes(
                    range=[HISTORY_START - 0.5, HISTORY_END + 0.5],
                    dtick=1, tickformat="d", title="Year",
                )
                fig.update_yaxes(title="Rating")
                st.plotly_chart(fig, key="player_history")

# ---------------------------------------------------------------------------
# COUNTRY AVERAGE RATING HISTORY
# ---------------------------------------------------------------------------


@st.cache_data
def country_rating_history(
    fide_code: str, rtype: str, title_filter, include_inactive: bool
) -> pd.DataFrame:
    """Get the average rating for one federation in each year."""
    sql = f"""
        SELECT CAST(year AS INTEGER) AS year,
               ROUND(AVG(CAST(rating AS INTEGER)), 1) AS average_rating,
               COUNT(*) AS number_of_players
        FROM {SOURCE_TABLE}
        WHERE federation = ?
          AND CAST(rating_type AS TEXT) = ?
          AND CAST(rating AS INTEGER) > 0
          AND {title_condition(title_filter)}
          AND {inactive_player_condition(include_inactive)}
        GROUP BY year
        ORDER BY year
    """
    return _run_raw(sql, (fide_code, rtype))


@st.cache_data
def women_top10_rank_history(
    fide_code: str, rtype: str, title_filter, include_inactive: bool
) -> pd.DataFrame:
    """Get the median overall rank of the top 10 women in each year's list."""
    sql = f"""
        WITH ranked_players AS (
            SELECT CAST(year AS INTEGER) AS year,
                   player_id,
                   sex,
                   CAST(rating AS INTEGER) AS rating,
                   ROW_NUMBER() OVER (
                       PARTITION BY year
                       ORDER BY CAST(rating AS INTEGER) DESC, name, player_id
                   ) AS overall_rank
            FROM {SOURCE_TABLE}
            WHERE federation = ?
              AND CAST(rating_type AS TEXT) = ?
              AND CAST(rating AS INTEGER) > 0
              AND {title_condition(title_filter)}
              AND {inactive_player_condition(include_inactive)}
        ),
        ranked_women AS (
            SELECT year,
                   overall_rank,
                   ROW_NUMBER() OVER (
                       PARTITION BY year ORDER BY overall_rank
                   ) AS women_rank
            FROM ranked_players
            WHERE sex = 'F'
        ),
        top_women AS (
            SELECT year, overall_rank
            FROM ranked_women
            WHERE women_rank <= 10
        ),
        median_candidates AS (
            SELECT year,
                   overall_rank,
                   ROW_NUMBER() OVER (
                       PARTITION BY year ORDER BY overall_rank
                   ) AS median_position,
                   COUNT(*) OVER (PARTITION BY year) AS women_count
            FROM top_women
        )
        SELECT year,
               AVG(overall_rank) AS median_overall_rank,
               MAX(women_count) AS women_in_top_10
        FROM median_candidates
        WHERE median_position IN ((women_count + 1) / 2, (women_count + 2) / 2)
        GROUP BY year
        ORDER BY year
    """
    return _run_raw(sql, (fide_code, rtype))


st.divider()
st.header("Country average rating history")

country_hist = country_rating_history(
    fide_code, str(rating_type), TITLE_FILTER, SHOW_INACTIVE
)

if country_hist.empty:
    st.info("No rating history found for this country, rating type and title selection.")
else:
    fig = px.line(
        country_hist,
        x="year",
        y="average_rating",
        markers=True,
        title=f"{countries[fide_code]['name']}: Average {rating_type} Rating Over Time",
        hover_data=["number_of_players"],
    )

    fig.update_xaxes(
        range=[HISTORY_START - 0.5, HISTORY_END + 0.5],
        dtick=1,
        tickformat="d",
        title="Year",
    )
    fig.update_yaxes(title="Average Rating")

    st.plotly_chart(fig, key="country_history")

st.divider()
st.header("Women's top 10 median overall rank history")

women_rank_hist = women_top10_rank_history(
    fide_code, str(rating_type), TITLE_FILTER, SHOW_INACTIVE
)

if women_rank_hist.empty:
    st.info("No women's rating history found for this country and rating type.")
else:
    fig = px.line(
        women_rank_hist,
        x="year",
        y="median_overall_rank",
        markers=True,
        title=(
            f"{countries[fide_code]['name']}: Women's Top 10 Median "
            f"Overall {rating_type} Rank Over Time"
        ),
        hover_data=["women_in_top_10"],
    )

    fig.update_xaxes(
        range=[HISTORY_START - 0.5, HISTORY_END + 0.5],
        dtick=1,
        tickformat="d",
        title="Year",
    )
    fig.update_yaxes(title="Median overall rank (1 = best)", autorange="reversed")

    st.plotly_chart(fig, key="women_top10_rank_history")


    st.header("Project Information!")
st.markdown("Created by Jesse Lapides and Addison Kahn")
st.subheader("Problem Question:")
st.markdown("""
- Chess has been seperated by gender for a long time. How has this affected the ratings of men and women in chess?
- How do chess ratings vary across different countries and federations, and what factors contribute to these variations?
""")
st.subheader("Data Sources:")
st.markdown("""
- Source: 
    - [FIDE Database](https://ratings.fide.com/download_lists.phtml)
- Key Characteristics:
    - Player ID
    - Name
    - Federation
    - Rating Type (Standard, Rapid, Blitz)
    - Rating
    - Year
    - Title (GM, IM, FM, CM, etc.)
    - Sex (M/F)
- Limitations:
    - The data was extremely large and we had to make the decision to only look at the month of November for each year from 2016 to 2026.
    - The data also included inactive or retired players which we had to filter out to get an accurate representation of current players.
    - The data was also initially in a .txt format which we then had to convert to a .csv format to be able to use it in our project.
- Ethical Considerations:
    - All of this data was publicly available and does not use any private information about any specific player.
    - By creating your own account FIDE, you agree to the terms of service which allows FIDE to collect this data.
""")
st.subheader("Analysis and Modeling:")
st.markdown("We decided to use multiple different visualizations to analyze the data. We used a choropleth map, a scatter plot, a line chart, and a bar chart to visualize the data. We also included a table, search, and filter functions.")
st.markdown("""
- Choropleth Map: This map shows the average rating of players in each country. The darker the color, the higher the average rating. The map also allows you to click on a country to see more information about that country.
- Scatter Plot: This chart shows the average top 10 ratings of men vs women in each country. The x-axis shows the average top 10 ratings of men and the y-axis shows the average top 10 ratings of women. 
- Line Chart: This chart shows the average rating of players in a specific country over time.
- Bar Chart: This chart shows the number of titled players in a specific country by sex.
- Table: This table shows the top 10 players in a specific country by rating. It also show the top 10 female players in a specific country by rating and their placement in the overall rankings for the country.
- Search: This function allows you to search for a specific player by name. 
- Filter: This function allows you to filter the data by many different options such as:
    - Rating year
    - Rating type (Standard, Rapid, Blitz)
    - Whether or not to include inactive or retired players
    - What the choropleth map shows (Mean rating, Median rating, Top rating, Percent male, Number of players)
    - Any titles that should be included in the analysis
""")
st.subheader("Results and Key Insights:")
st.markdown("""
- Most titled players in federations with significant data are men. Some countries with very few players have a higher percentage of women, but this is not statistically significant.
- While analyzing our data, we noticed just how important it was to remove inactive or retired players from our data. If we included inactive players, the number of players overtime becomes a monotonous graph because players are not removed from the database when they retire or become inactive. This is why we included the option to filter out inactive players in our analysis. This would obscure the effects of Covid19 for example.
- One key result we noticed was just how much higher the average ratings of men are compared to women. For example, in the US for all of the years and rating types we looked at, the highest rated woman was always rated lower than at least 50 men.
- Another key result we noticed was how much the Covid-19 pandemic affected the ratings. The ratings of players were really changed in the rapid and blitz time controls likely because of being able to play those online on Chess.com or any other platform. The ratings of players in the standard time control were not affected as much because that time control was not able to be played online.
- In our scatter plot graph, we have the line y = x set as the expected relationship between men's and women's ratings. In every year and rating type, almost all countries fall below that line. 
- One outlier we noticed was that China had a markedly closer average top 10 rating between men and women than other countries that have a statistically significant amount of data. 
- Every major country shows a nearly static percentage of male vs female players over the years.

**We can conclude that the gender gap in the chess community is a legitimate phenomenon, and it has not been closing over the ten years of data we analyzed.**
""")

