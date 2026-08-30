"""
Disaster Response Resource Allocation & Coordination Platform
Hackathon Prototype — built with Streamlit

Run with:  streamlit run app.py

Requires:  pip install streamlit pandas folium streamlit-folium
           (NGO Portal and Admin Console additionally need a local
           database.py providing connect_database() and create_database())

ACCESS MODEL
    Public (no login)   Home, Report Incident, Dashboard, Donor & Funding
    Admin only          Live Map, Resource Allocation, Admin Console
    NGO or admin        NGO Portal

    Admin sign-in defaults to admin / admin123 and can be overridden with
    the ADMIN_USERNAME and ADMIN_PASSWORD environment variables.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
from contextlib import closing
from urllib.parse import quote, quote_plus

import streamlit as st
import pandas as pd
from datetime import datetime
import math
import folium
from streamlit_folium import st_folium

from database import connect_database, create_database

# ─────────────────────────────────────────────────────────────
# PAGE CONFIG
# ─────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Disaster Response Platform",
    page_icon="🚨",
    layout="wide"
)

# ─────────────────────────────────────────────────────────────
# PRESET LOCATIONS (fake city zones with lat/lon — edit these
# to match whatever city/region you want your demo set in)
# ─────────────────────────────────────────────────────────────
ZONES = {
    "Paltan Bazaar, Guwahati":  (26.1858, 91.7362),
    "Chabua, Dibrugarh":        (27.4753, 95.1667),
    "Tarapur, Silchar":         (24.8467, 92.7897),
    "Cinnamara, Jorhat":        (26.7271, 94.1830),
    "Napaam, Tezpur":           (26.6961, 92.7943),
}

EMERGENCY_TYPES = ["Fire", "Medical", "Flood", "Trapped/Rescue", "Supplies Needed", "Other"]

# Base urgency by emergency type (out of 10)
TYPE_BASE_URGENCY = {
    "Fire": 9,
    "Trapped/Rescue": 9,
    "Medical": 8,
    "Flood": 6,
    "Supplies Needed": 3,
    "Other": 4,
}

# Keywords that bump up urgency if found in the description
URGENT_KEYWORDS = ["trapped", "unconscious", "bleeding", "children", "elderly",
                    "can't breathe", "collapsed", "drowning", "critical", "urgent"]

RESOURCE_TYPES = {
    "Fire": "Rescue Team",
    "Trapped/Rescue": "Rescue Team",
    "Medical": "Ambulance",
    "Flood": "Rescue Team",
    "Supplies Needed": "Supply Truck",
    "Other": "Rescue Team",
}


# ─────────────────────────────────────────────────────────────
# ACCESS CONTROL — which pages need which role
#
# "public"        anyone can open it
# "admin"         needs the admin sign-in
# "ngo_or_admin"  the NGO Portal's own login, or an admin viewing it
#
# The router in main() reads this table, so adding a page means adding
# one line here rather than hunting through the if/elif chain.
# ─────────────────────────────────────────────────────────────
PAGE_ACCESS = {
    "🏠 Home":                "public",
    "📝 Report Incident":     "public",
    "🗺️ Live Map":            "admin",
    "⚙️ Resource Allocation": "admin",
    "📊 Dashboard":           "public",
    "💰 Donor & Funding":     "public",
    "🏢 NGO Portal":          "ngo_or_admin",
    "🔐 Admin Console":       "admin",
}

# Shown on the sign-in screen so a locked page still looks like that page
# rather than a blank error, and the reason it is locked is explicit.
PAGE_LOCK_COPY = {
    "🗺️ Live Map": (
        "🗺️ Live Incident & Resource Map",
        "The map plots the exact location of every distress report, including "
        "the ones naming trapped and injured people. It is restricted to "
        "coordination staff.",
    ),
    "⚙️ Resource Allocation": (
        "⚙️ Resource Allocation",
        "Running the allocator deploys real ambulances and rescue teams. Only "
        "coordination staff can dispatch.",
    ),
    "🔐 Admin Console": (
        "🔐 Admin Console",
        "NGO approvals, request approvals, and cross-camp monitoring.",
    ),
}


# ─────────────────────────────────────────────────────────────
# DONOR MODULE — region config, data, and logic
# (kept as its own self-contained section; REGION below controls
# which relief-camp dataset the Donor page shows)
# ─────────────────────────────────────────────────────────────
DONOR_REGION = "assam"          # "assam" or "coastal_karnataka"

DONOR_REGIONS = {
    "assam": {
        "title": "Assam flood relief",
        "subtitle": "Upper Assam - Brahmaputra and Dikhow basins",
        "hub": {
            "name": "Cinnamara Forward Staging Hub",
            "address": "Cinnamara, Jorhat, Assam",
            "pincode": "785001",              # VERIFY
            "contact": "Relief Desk 9XXXXXXXXX",
            "note": "Cinnamara, Jorhat is the forward hub for Chabua and "
                    "Tarapur. Paltan Bazaar, Guwahati is the state-level hub "
                    "for quick-commerce orders.",
        },
        "quick_commerce_hub": "Paltan Bazaar, Guwahati - 781001",
        "camps": {
            "Paltan Bazaar, Guwahati":  (26.1858, 91.7362),
            "Chabua, Dibrugarh":        (27.4753, 95.1667),
            "Tarapur, Silchar":         (24.8467, 92.7897),
            "Cinnamara, Jorhat":        (26.7271, 94.1830),
            "Napaam, Tezpur":           (26.6961, 92.7943),
        },
    },
    "coastal_karnataka": {
        "title": "Dakshina Kannada flood relief",
        "subtitle": "Netravathi and Gurupura basins",
        "hub": {
            "name": "Surathkal Staging Hub",
            "address": "NITK Campus Road, Surathkal, Mangaluru",
            "pincode": "575025",              # VERIFY
            "contact": "Relief Desk 9XXXXXXXXX",
            "note": "Surathkal sits outside the flood zone, so delivery "
                    "services still reach it.",
        },
        "quick_commerce_hub": "Mangaluru, Karnataka - 575001",
        "camps": {
            "Bantwal Relief Camp": (12.89, 75.03),
            "Ullal Shelter":       (12.80, 74.85),
            "Moodbidri Camp":      (13.07, 74.99),
            "Belthangady Camp":    (13.00, 75.29),
        },
    },
}

DONOR_R = DONOR_REGIONS[DONOR_REGION]
DONOR_HUB = DONOR_R["hub"]
DONOR_CAMPS = list(DONOR_R["camps"])

DONOR_RELIEF_LIST_URL = "https://www.amazon.in/hz/wishlist/ls/PASTE_YOUR_LIST_ID"
DONOR_AMAZON_SEARCH = "https://www.amazon.in/s?k={q}"

# PLACEHOLDER - swap for a real, verified NGO before launch.
# Never publish bank details you are not authorised to display.
DONOR_NGO = {
    "name": "Brahmaputra Relief Trust (DEMO)",
    "account": "0000 0000 0000 0000",
    "ifsc": "DEMO0000000",
    "bank": "Demo Bank, Jorhat Branch",
    "upi_id": "demo@upi",
    "registration": "Demo registration - not a real entity",
}

DONOR_COST = {
    "Rice": 60, "Toor dal": 160, "Salt": 28, "Drinking water": 12,
    "ORS sachets": 20, "Halogen tablets": 5, "Mosquito nets": 250,
    "Tarpaulin sheets": 400, "Sanitary pads": 90, "Dettol antiseptic": 220,
}
DONOR_RICE_PER_MEAL_KG = 0.15
DONOR_RANK = {"critical": 0, "high": 1, "medium": 2}


def donor_seed_for(region):
    """Seed data for the donor needs board — replace with a real backend later."""
    c = list(DONOR_REGIONS[region]["camps"])
    return [
        dict(item="Rice", unit="kg", pack=10, search="India Gate rice 10kg",
             product_url="", required=2000, reached=620, transit=180,
             priority="critical", camp=c[0]),
        dict(item="Toor dal", unit="kg", pack=5, search="toor dal 5kg",
             product_url="", required=800, reached=210, transit=90,
             priority="high", camp=c[0]),
        dict(item="Halogen tablets", unit="strips", pack=10,
             search="halogen water purification tablets",
             product_url="", required=5000, reached=400, transit=0,
             priority="critical", camp=c[1]),
        dict(item="Mosquito nets", unit="units", pack=1,
             search="mosquito net double bed",
             product_url="", required=1200, reached=95, transit=40,
             priority="critical", camp=c[1]),
        dict(item="Tarpaulin sheets", unit="sheets", pack=1,
             search="tarpaulin sheet waterproof 12x15",
             product_url="", required=600, reached=180, transit=60,
             priority="high", camp=c[2]),
        dict(item="Sanitary pads", unit="packs", pack=1,
             search="Whisper sanitary pads XL 30 pack",
             product_url="", required=900, reached=42, transit=0,
             priority="critical", camp=c[2]),
        dict(item="ORS sachets", unit="packs", pack=1,
             search="ORS electrolyte sachets",
             product_url="", required=1500, reached=180, transit=70,
             priority="critical", camp=c[3]),
        dict(item="Dettol antiseptic", unit="bottles", pack=1,
             search="Dettol antiseptic liquid 550ml",
             product_url="", required=400, reached=85, transit=25,
             priority="high", camp=c[3]),
        dict(item="Drinking water", unit="litres", pack=12,
             search="packaged drinking water 1 litre pack of 12",
             product_url="", required=4000, reached=3300, transit=250,
             priority="critical", camp=c[0]),
        dict(item="Salt", unit="packs", pack=1, search="Tata Salt 1kg",
             product_url="", required=500, reached=500, transit=0,
             priority="medium", camp=c[1]),
    ]


def donor_still_needed(row):
    return max(int(row["required"]) - int(row["reached"]) - int(row["transit"]), 0)


def donor_urgency(row):
    return (DONOR_RANK.get(row["priority"], 3), -donor_still_needed(row) / row["required"])


def donor_amazon_link(row):
    if row.get("product_url"):
        return row["product_url"]
    return DONOR_AMAZON_SEARCH.format(q=quote_plus(row["search"]))


def donor_packs_needed(qty, pack):
    return max(round(qty / pack), 1)


def donor_upi_link(amount):
    """Opens GPay / PhonePe / Paytm on a phone with the amount filled in."""
    note = quote(f"{DONOR_R['title']} donation")
    return (f"upi://pay?pa={DONOR_NGO['upi_id']}&pn={quote(DONOR_NGO['name'])}"
            f"&am={amount}&cu=INR&tn={note}")


def donor_impact_of(rupees, df):
    """Applies money to the worst shortfall first, so the figure is derived."""
    lines, left = [], rupees
    short = df[df["_left"] > 0].copy()
    if short.empty:
        return lines, left
    short["_k"] = short.apply(donor_urgency, axis=1)
    for _, row in short.sort_values("_k").iterrows():
        price = DONOR_COST.get(row["item"])
        if not price or left < price:
            continue
        units = min(int(left // price), int(row["_left"]))
        if units < 1:
            continue
        lines.append((row["item"], units, row["unit"], units * price))
        left -= units * price
        if left < 10:
            break
    return lines, left


# ─────────────────────────────────────────────────────────────
# NGO PORTAL MODULE — auth, camps, requests, inventory
# (backed by a local database.py providing connect_database() /
# create_database(); every function here is prefixed ngo_ to keep
# it isolated from the rest of the app)
# ─────────────────────────────────────────────────────────────
NGO_URGENCY_SCORES = {"Low": 1, "Medium": 2, "High": 3, "Critical": 4}
NGO_URGENCY_LEVELS = list(NGO_URGENCY_SCORES)


# --- passwords ---------------------------------------------------

def ngo_hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)
    return f"pbkdf2${salt.hex()}${digest.hex()}"


def ngo_verify_password(password: str, stored: str) -> bool:
    """True if the password matches. Accepts legacy plaintext rows."""
    if not stored.startswith("pbkdf2$"):
        return hmac.compare_digest(password, stored)
    _, salt_hex, digest_hex = stored.split("$")
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 100_000
    )
    return hmac.compare_digest(digest.hex(), digest_hex)


# --- data access ---------------------------------------------------
# No st.* calls below this line. These are pure functions: data in, data out.

def ngo_conn():
    """Connection with dict-style row access."""
    conn = connect_database()
    conn.row_factory = sqlite3.Row
    return conn


def ngo_create_ngo(name, contact, phone, email, password) -> int:
    with closing(ngo_conn()) as conn:
        cur = conn.execute(
            """INSERT INTO ngos (ngo_name, contact_person, phone, email, password)
               VALUES (?, ?, ?, ?, ?)""",
            (name, contact, phone, email, ngo_hash_password(password)),
        )
        conn.commit()
        return cur.lastrowid


def ngo_authenticate_ngo(ngo_id: int, password: str) -> dict | None:
    """
    Returns the NGO row on a correct password, else None.

    Status is NOT checked here -- the caller needs to tell "wrong password"
    apart from "correct password, still pending approval".
    """
    with closing(ngo_conn()) as conn:
        row = conn.execute(
            "SELECT ngo_id, ngo_name, status, password FROM ngos WHERE ngo_id = ?",
            (ngo_id,),
        ).fetchone()

        if row is None or not ngo_verify_password(password, row["password"]):
            return None

        # Transparent upgrade: a legacy plaintext row becomes hashed the first
        # time its owner logs in successfully.
        if not row["password"].startswith("pbkdf2$"):
            conn.execute(
                "UPDATE ngos SET password = ? WHERE ngo_id = ?",
                (ngo_hash_password(password), ngo_id),
            )
            conn.commit()

        return {"ngo_id": row["ngo_id"], "ngo_name": row["ngo_name"],
                "status": row["status"]}


def ngo_create_camp(ngo_id, camp_name, location, population) -> int:
    with closing(ngo_conn()) as conn:
        cur = conn.execute(
            """INSERT INTO camps (camp_name, location, population, ngo_id)
               VALUES (?, ?, ?, ?)""",
            (camp_name, location, population, ngo_id),
        )
        conn.commit()
        return cur.lastrowid


def ngo_list_camps(ngo_id: int) -> list[dict]:
    with closing(ngo_conn()) as conn:
        rows = conn.execute(
            """SELECT camp_id, camp_name, location, population
               FROM camps WHERE ngo_id = ? ORDER BY camp_id""",
            (ngo_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def ngo_camp_belongs_to(camp_id: int, ngo_id: int) -> bool:
    """
    Ownership belongs in the data layer, not in the widget: a selectbox
    constrains what is easy to pick, not what can be submitted.
    """
    with closing(ngo_conn()) as conn:
        return conn.execute(
            "SELECT 1 FROM camps WHERE camp_id = ? AND ngo_id = ?",
            (camp_id, ngo_id),
        ).fetchone() is not None


def ngo_create_requests(camp_id: int, items: list[dict]) -> int:
    """
    Insert one or many requests in a single transaction.

    All-or-nothing matters here: a half-written batch leaves a camp with an
    incomplete needs list, which is worse than no list at all.
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload = [
        (camp_id, i["item"], int(i["quantity"]), i["urgency"],
         NGO_URGENCY_SCORES[i["urgency"]], now)
        for i in items
    ]
    with closing(ngo_conn()) as conn:
        conn.executemany(
            """INSERT INTO requests
               (camp_id, item, quantity_required, quantity_received,
                urgency, priority_score, request_time, status)
               VALUES (?, ?, ?, 0, ?, ?, ?, 'Pending')""",
            payload,
        )
        conn.commit()
    return len(payload)


def ngo_list_requests(ngo_id: int) -> list[dict]:
    with closing(ngo_conn()) as conn:
        rows = conn.execute(
            """SELECT requests.request_id, camps.camp_name, requests.item,
                      requests.quantity_required, requests.quantity_received,
                      requests.urgency, requests.status, requests.request_time
               FROM requests
               JOIN camps ON requests.camp_id = camps.camp_id
               WHERE camps.ngo_id = ?
               ORDER BY requests.priority_score DESC, requests.request_time DESC""",
            (ngo_id,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["shortage"] = d["quantity_required"] - d["quantity_received"]
        d["fulfilled"] = (
            d["quantity_received"] / d["quantity_required"]
            if d["quantity_required"] else 0.0
        )
        out.append(d)
    return out


def ngo_list_inventory(ngo_id: int) -> list[dict]:
    with closing(ngo_conn()) as conn:
        rows = conn.execute(
            """SELECT camps.camp_name, inventory.item, inventory.quantity_available
               FROM inventory
               JOIN camps ON inventory.camp_id = camps.camp_id
               WHERE camps.ngo_id = ?
               ORDER BY camps.camp_name, inventory.item""",
            (ngo_id,),
        ).fetchall()
    return [dict(r) for r in rows]


@st.cache_resource
def ngo_init_db():
    """cache_resource runs this once per server, not once per rerun."""
    create_database()
    return True


# ─────────────────────────────────────────────────────────────
# ADMIN MODULE — credentials, approvals, and monitoring queries
#
# Ported from the standalone admin CLI. The SQL is the same; only the
# input()/print() shell is gone. Every function here is prefixed admin_
# to keep it isolated from the rest of the app, the same way donor_ and
# ngo_ are.
# ─────────────────────────────────────────────────────────────
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

ADMIN_NGO_STATUSES = ["Pending", "Approved", "Rejected"]
ADMIN_REQUEST_STATUSES = ["Pending", "Approved", "Rejected"]


def admin_check_credentials(username: str, password: str) -> bool:
    """
    Both halves are always compared, so the check takes the same time
    whether the username was wrong or the password was.
    """
    user_ok = hmac.compare_digest(
        username.strip().encode(), ADMIN_USERNAME.encode()
    )
    pass_ok = hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode())
    return user_ok and pass_ok


# --- data access ---------------------------------------------------
# No st.* calls below this line. Pure functions: data in, data out.

def admin_conn():
    """Connection with dict-style row access."""
    conn = connect_database()
    conn.row_factory = sqlite3.Row
    return conn


def admin_list_ngos(status: str | None = None) -> list[dict]:
    """Every NGO, or just those in one status. Never selects the password."""
    sql = """SELECT ngo_id, ngo_name, contact_person, phone, email, status
             FROM ngos"""
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY ngo_id"
    with closing(admin_conn()) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def admin_set_ngo_status(ngo_id: int, new_status: str) -> int:
    """
    Moves a Pending NGO to Approved or Rejected.

    The `AND status = 'Pending'` guard is the whole point: two admins
    clicking at once cannot flip an already-decided row, and the rowcount
    tells the caller which of them actually made the change.
    """
    with closing(admin_conn()) as conn:
        cur = conn.execute(
            """UPDATE ngos SET status = ?
               WHERE ngo_id = ? AND status = 'Pending'""",
            (new_status, ngo_id),
        )
        conn.commit()
        return cur.rowcount


def admin_list_camps() -> list[dict]:
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT camps.camp_id, camps.camp_name, camps.location,
                      camps.population, ngos.ngo_name
               FROM camps
               JOIN ngos ON camps.ngo_id = ngos.ngo_id
               ORDER BY ngos.ngo_name, camps.camp_id"""
        ).fetchall()
    return [dict(r) for r in rows]


def admin_list_pending_requests() -> list[dict]:
    """The approval queue, highest priority score first."""
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT requests.request_id, ngos.ngo_name, camps.camp_name,
                      camps.location, requests.item, requests.quantity_required,
                      requests.urgency, requests.priority_score,
                      requests.request_time
               FROM requests
               JOIN camps ON requests.camp_id = camps.camp_id
               JOIN ngos ON camps.ngo_id = ngos.ngo_id
               WHERE requests.status = 'Pending'
               ORDER BY requests.priority_score DESC"""
        ).fetchall()
    return [dict(r) for r in rows]


def admin_list_all_requests() -> list[dict]:
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT requests.request_id, ngos.ngo_name, camps.camp_name,
                      requests.item, requests.quantity_required,
                      requests.quantity_received, requests.urgency,
                      requests.status
               FROM requests
               JOIN camps ON requests.camp_id = camps.camp_id
               JOIN ngos ON camps.ngo_id = ngos.ngo_id
               ORDER BY requests.priority_score DESC"""
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["shortage"] = d["quantity_required"] - d["quantity_received"]
        out.append(d)
    return out


def admin_set_request_status(request_id: int, new_status: str) -> int:
    """Same Pending-only guard as NGO approval. Returns rows changed."""
    with closing(admin_conn()) as conn:
        cur = conn.execute(
            """UPDATE requests SET status = ?
               WHERE request_id = ? AND status = 'Pending'""",
            (new_status, request_id),
        )
        conn.commit()
        return cur.rowcount


def admin_list_donations() -> list[dict]:
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT donations.donation_id, donors.name AS donor_name,
                      donations.item, donations.quantity, donations.status
               FROM donations
               JOIN donors ON donations.donor_id = donors.donor_id
               ORDER BY donations.donation_id"""
        ).fetchall()
    return [dict(r) for r in rows]


def admin_list_vehicles() -> list[dict]:
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT vehicle_id, vehicle_number, capacity,
                      current_location, availability
               FROM vehicles
               ORDER BY vehicle_id"""
        ).fetchall()
    return [dict(r) for r in rows]


def admin_list_deliveries() -> list[dict]:
    """LEFT JOIN on vehicles: a delivery can exist before a van is assigned."""
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT deliveries.delivery_id, camps.camp_name,
                      vehicles.vehicle_number, deliveries.status,
                      deliveries.qr_code
               FROM deliveries
               JOIN camps ON deliveries.camp_id = camps.camp_id
               LEFT JOIN vehicles ON deliveries.vehicle_id = vehicles.vehicle_id
               ORDER BY deliveries.delivery_id"""
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["vehicle_number"] = d["vehicle_number"] or "Not assigned"
        out.append(d)
    return out


def admin_list_inventory() -> list[dict]:
    with closing(admin_conn()) as conn:
        rows = conn.execute(
            """SELECT camps.camp_name, ngos.ngo_name, inventory.item,
                      inventory.quantity_available
               FROM inventory
               JOIN camps ON inventory.camp_id = camps.camp_id
               JOIN ngos ON camps.ngo_id = ngos.ngo_id
               ORDER BY ngos.ngo_name, camps.camp_name, inventory.item"""
        ).fetchall()
    return [dict(r) for r in rows]


def admin_queue_counts() -> dict:
    """One round trip for the header metrics instead of five."""
    with closing(admin_conn()) as conn:
        row = conn.execute(
            """SELECT
                 (SELECT COUNT(*) FROM ngos WHERE status = 'Pending')     AS ngos_pending,
                 (SELECT COUNT(*) FROM ngos WHERE status = 'Approved')    AS ngos_approved,
                 (SELECT COUNT(*) FROM requests WHERE status = 'Pending') AS requests_pending,
                 (SELECT COUNT(*) FROM camps)                             AS camps_total"""
        ).fetchone()
    return dict(row)


# ─────────────────────────────────────────────────────────────
# SESSION STATE INITIALIZATION
# (Critical: without this, data resets on every rerun)
# ─────────────────────────────────────────────────────────────
def init_session_state():
    if "reports" not in st.session_state:
        st.session_state.reports = []

    if "resources" not in st.session_state:
        st.session_state.resources = [
            {"id": 1, "type": "Ambulance", "name": "Ambulance 1", "location": "Paltan Bazaar, Guwahati", "status": "Available"},
            {"id": 2, "type": "Ambulance", "name": "Ambulance 2", "location": "Chabua, Dibrugarh", "status": "Available"},
            {"id": 3, "type": "Rescue Team", "name": "Rescue Team Alpha", "location": "Tarapur, Silchar", "status": "Available"},
            {"id": 4, "type": "Rescue Team", "name": "Rescue Team Bravo", "location": "Cinnamara, Jorhat", "status": "Available"},
            {"id": 5, "type": "Rescue Team", "name": "Rescue Team Charlie", "location": "Napaam, Tezpur", "status": "Available"},
            {"id": 6, "type": "Supply Truck", "name": "Supply Truck 1", "location": "Paltan Bazaar, Guwahati", "status": "Available"},
            {"id": 7, "type": "Shelter", "name": "Shelter North", "location": "Chabua, Dibrugarh", "status": "Available", "capacity": 200},
            {"id": 8, "type": "Shelter", "name": "Shelter South", "location": "Napaam, Tezpur", "status": "Available", "capacity": 150},
        ]

    if "next_report_id" not in st.session_state:
        st.session_state.next_report_id = 1


def init_donor_session_state():
    """Seed the donor needs board once, or re-seed if the region is switched."""
    if "needs" not in st.session_state or st.session_state.get("_donor_region") != DONOR_REGION:
        st.session_state.needs = pd.DataFrame(donor_seed_for(DONOR_REGION))
        st.session_state._donor_region = DONOR_REGION


def init_ngo_session_state():
    if "ngo_id" not in st.session_state:
        st.session_state.ngo_id = None
        st.session_state.ngo_name = None


def init_admin_session_state():
    if "is_admin" not in st.session_state:
        st.session_state.is_admin = False
    if "admin_viewing_ngo" not in st.session_state:
        st.session_state.admin_viewing_ngo = None


# ─────────────────────────────────────────────────────────────
# CORE LOGIC FUNCTIONS
# ─────────────────────────────────────────────────────────────
def calculate_urgency(emergency_type, description):
    """Simple rule-based urgency scoring (stand-in for an AI model)."""
    score = TYPE_BASE_URGENCY.get(emergency_type, 4)
    description_lower = description.lower()
    for keyword in URGENT_KEYWORDS:
        if keyword in description_lower:
            score += 1
    return min(score, 10)  # cap at 10


def urgency_label(score):
    if score >= 8:
        return "Critical", "red"
    elif score >= 5:
        return "High", "orange"
    else:
        return "Moderate", "green"


def haversine_distance(coord1, coord2):
    """Distance in km between two (lat, lon) points."""
    lat1, lon1 = coord1
    lat2, lon2 = coord2
    R = 6371  # Earth radius in km
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (math.sin(d_lat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(d_lon / 2) ** 2)
    c = 2 * math.asin(math.sqrt(a))
    return R * c


def find_nearest_available_resource(report):
    """Find nearest available resource matching the required type."""
    needed_type = RESOURCE_TYPES.get(report["type"], "Rescue Team")
    report_coords = ZONES[report["location"]]

    best_resource = None
    best_distance = float("inf")

    for resource in st.session_state.resources:
        if resource["type"] == needed_type and resource["status"] == "Available":
            resource_coords = ZONES[resource["location"]]
            distance = haversine_distance(report_coords, resource_coords)
            if distance < best_distance:
                best_distance = distance
                best_resource = resource

    return best_resource, best_distance if best_resource else None


def run_allocation():
    """Assign nearest available resource to every pending report."""
    assignments_made = 0
    for report in st.session_state.reports:
        if report["status"] == "Pending":
            resource, distance = find_nearest_available_resource(report)
            if resource:
                report["status"] = "Assigned"
                report["assigned_to"] = resource["name"]
                report["distance_km"] = round(distance, 2)
                resource["status"] = "Deployed"
                assignments_made += 1
    return assignments_made


# ─────────────────────────────────────────────────────────────
# ACCESS GATE — shown in place of a restricted page
# ─────────────────────────────────────────────────────────────
def require_admin(page: str) -> bool:
    """
    True if the visitor is signed in as admin. Otherwise it draws the
    sign-in form in place of the page and returns False.

    Nothing about the protected page is computed or sent to the browser
    until this returns True — Streamlit renders server-side, so a locked
    page is genuinely absent, not just hidden with CSS.
    """
    if st.session_state.is_admin:
        return True

    title, reason = PAGE_LOCK_COPY.get(page, (page, "Coordination staff only."))
    st.title(title)
    st.info(f"🔒 {reason}")

    left, _ = st.columns([1, 1])
    with left:
        with st.form(f"admin_gate_{page}"):
            st.markdown("**Admin sign-in**")
            username = st.text_input("Username", key=f"admin_user_{page}")
            password = st.text_input("Password", type="password",
                                     key=f"admin_pass_{page}")
            unlocked = st.form_submit_button("Sign in", type="primary",
                                             width="stretch")

        if unlocked:
            if admin_check_credentials(username, password):
                st.session_state.is_admin = True
                st.rerun()
            else:
                st.error("That username and password do not match.")

    st.caption("Public pages — Report Incident, Dashboard, and Donor & Funding "
               "— stay open in the sidebar.")
    return False


# ─────────────────────────────────────────────────────────────
# UI: SIDEBAR NAVIGATION
# ─────────────────────────────────────────────────────────────
def render_sidebar():
    st.sidebar.title("🚨 Disaster Response")
    st.sidebar.markdown("Resource Allocation & Coordination Platform")
    st.sidebar.markdown("---")
    page = st.sidebar.radio(
        "Navigate",
        ["🏠 Home", "📝 Report Incident", "🗺️ Live Map", "⚙️ Resource Allocation",
         "📊 Dashboard", "💰 Donor & Funding", "🏢 NGO Portal", "🔐 Admin Console"]
    )
    st.sidebar.markdown("---")
    st.sidebar.metric("Active Incidents", len([r for r in st.session_state.reports if r["status"] != "Resolved"]))
    st.sidebar.metric("Available Resources", len([r for r in st.session_state.resources if r["status"] == "Available"]))

    # --- admin session strip (added by the access-control integration) ---
    st.sidebar.markdown("---")
    if st.session_state.is_admin:
        st.sidebar.success("Signed in as admin")
        pending = admin_queue_counts()
        if pending["ngos_pending"] or pending["requests_pending"]:
            st.sidebar.caption(
                f"Waiting on you: {pending['ngos_pending']} NGO(s), "
                f"{pending['requests_pending']} request(s)."
            )
        if st.sidebar.button("Sign out of admin", width="stretch"):
            st.session_state.is_admin = False
            st.session_state.admin_viewing_ngo = None
            st.rerun()
    else:
        st.sidebar.caption(
            "🔒 Live Map, Resource Allocation and the Admin Console need an "
            "admin sign-in. Everything else is open."
        )

    return page


# ─────────────────────────────────────────────────────────────
# PAGE 1: HOME
# ─────────────────────────────────────────────────────────────
def render_home():
    st.title("🚨 Disaster Response Resource Allocation & Coordination Platform")
    st.markdown(
        """
        Coordinating distress reports, rescue teams, shelters, ambulances, and supplies
        during disasters — with AI-assisted prioritization and smart resource allocation.
        """
    )

    st.markdown("### How it works")
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.info("**1. Report**\n\nCitizens submit distress reports with location and details.")
    with col2:
        st.info("**2. Prioritize**\n\nAI analyzes urgency and ranks incidents.")
    with col3:
        st.info("**3. Allocate**\n\nAlgorithm matches the nearest available resource.")
    with col4:
        st.info("**4. Coordinate**\n\nDashboard tracks live progress across all teams.")

    st.markdown("---")
    st.markdown("### Current Snapshot")
    total = len(st.session_state.reports)
    pending = len([r for r in st.session_state.reports if r["status"] == "Pending"])
    assigned = len([r for r in st.session_state.reports if r["status"] == "Assigned"])
    resolved = len([r for r in st.session_state.reports if r["status"] == "Resolved"])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Incidents", total)
    c2.metric("Pending", pending)
    c3.metric("Assigned", assigned)
    c4.metric("Resolved", resolved)

    if total == 0:
        st.warning("No incidents reported yet. Go to **Report Incident** to submit one, or load demo data below.")

    if st.button("⚡ Load Demo Data (for testing/presentation)"):
        load_demo_data()
        st.success("Demo data loaded! Check the Dashboard and Live Map.")
        st.rerun()


def load_demo_data():
    """Preload a few fake reports so the demo doesn't look empty."""
    demo_reports = [
        {"type": "Fire", "description": "Building on fire, people trapped inside", "location": "Paltan Bazaar, Guwahati"},
        {"type": "Medical", "description": "Elderly person unconscious, needs urgent help", "location": "Chabua, Dibrugarh"},
        {"type": "Flood", "description": "Street flooded, water rising near homes", "location": "Tarapur, Silchar"},
        {"type": "Supplies Needed", "description": "Shelter running low on food and water", "location": "Napaam, Tezpur"},
        {"type": "Trapped/Rescue", "description": "Family trapped on rooftop after collapse", "location": "Cinnamara, Jorhat"},
    ]
    for d in demo_reports:
        submit_report(d["type"], d["description"], d["location"])


def submit_report(emergency_type, description, location):
    urgency = calculate_urgency(emergency_type, description)
    report = {
        "id": st.session_state.next_report_id,
        "type": emergency_type,
        "description": description,
        "location": location,
        "urgency": urgency,
        "status": "Pending",
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "assigned_to": None,
        "distance_km": None,
    }
    st.session_state.reports.append(report)
    st.session_state.next_report_id += 1


# ─────────────────────────────────────────────────────────────
# PAGE 2: REPORT INCIDENT
# ─────────────────────────────────────────────────────────────
def render_report_form():
    st.title("📝 Report a Distress Incident")
    st.markdown("Fill out this form to report an emergency. Reports are prioritized automatically.")

    with st.form("report_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            emergency_type = st.selectbox("Emergency Type", EMERGENCY_TYPES)
            location = st.selectbox("Location", list(ZONES.keys()))
        with col2:
            reporter_name = st.text_input("Your Name (optional)")
            contact = st.text_input("Contact Number (optional)")

        description = st.text_area(
            "Describe the situation",
            placeholder="e.g. Building on fire, several people trapped on the second floor..."
        )

        submitted = st.form_submit_button("🚨 Submit Report", width="stretch")

        if submitted:
            if not description.strip():
                st.error("Please describe the situation before submitting.")
            else:
                submit_report(emergency_type, description, location)
                st.success("✅ Report submitted successfully! It has been added to the priority queue.")

    # Show recent reports right below the form for immediate feedback
    if st.session_state.reports:
        st.markdown("---")
        st.markdown("### Recently Submitted Reports")
        recent = st.session_state.reports[-5:][::-1]
        for r in recent:
            label, color = urgency_label(r["urgency"])
            st.markdown(
                f"**#{r['id']} — {r['type']}** at {r['location']} | "
                f":{color}[Urgency: {label} ({r['urgency']}/10)] | Status: {r['status']}"
            )


# ─────────────────────────────────────────────────────────────
# PAGE 3: LIVE MAP
# ─────────────────────────────────────────────────────────────
def render_map():
    st.title("🗺️ Live Incident & Resource Map")

    filter_option = st.radio(
        "Filter incidents shown:",
        ["All", "Critical Only", "Pending Only"],
        horizontal=True
    )

    reports = st.session_state.reports
    if filter_option == "Critical Only":
        reports = [r for r in reports if r["urgency"] >= 8]
    elif filter_option == "Pending Only":
        reports = [r for r in reports if r["status"] == "Pending"]

    # Center map on the average of all zone coordinates
    avg_lat = sum(coord[0] for coord in ZONES.values()) / len(ZONES)
    avg_lon = sum(coord[1] for coord in ZONES.values()) / len(ZONES)
    m = folium.Map(location=[avg_lat, avg_lon], zoom_start=8)

    # Plot incidents
    for r in reports:
        lat, lon = ZONES[r["location"]]
        label, color = urgency_label(r["urgency"])
        folium.CircleMarker(
            location=[lat, lon],
            radius=10,
            color=color,
            fill=True,
            fill_color=color,
            fill_opacity=0.7,
            popup=f"#{r['id']} {r['type']} — {label} urgency\n{r['description']}"
        ).add_to(m)

    # Plot resources
    for res in st.session_state.resources:
        lat, lon = ZONES[res["location"]]
        icon_color = "blue" if res["status"] == "Available" else "gray"
        folium.Marker(
            location=[lat, lon],
            popup=f"{res['name']} ({res['status']})",
            icon=folium.Icon(color=icon_color, icon="info-sign")
        ).add_to(m)

    col1, col2 = st.columns([2, 1])
    with col1:
        st_folium(m, width=700, height=500)
    with col2:
        st.markdown("#### Legend")
        st.markdown("🔴 Critical urgency incident")
        st.markdown("🟠 High urgency incident")
        st.markdown("🟢 Moderate urgency incident")
        st.markdown("🔵 Available resource")
        st.markdown("⚪ Deployed resource")

        st.markdown("#### Incidents Shown")
        if reports:
            for r in reports:
                st.write(f"**#{r['id']}** {r['type']} — {r['location']}")
        else:
            st.write("No incidents match this filter.")


# ─────────────────────────────────────────────────────────────
# PAGE 4: RESOURCE ALLOCATION
# ─────────────────────────────────────────────────────────────
def render_allocation():
    st.title("⚙️ Resource Allocation")
    st.markdown("Run the allocation algorithm to match pending incidents with the nearest available resource.")

    pending_count = len([r for r in st.session_state.reports if r["status"] == "Pending"])
    st.metric("Pending Incidents Awaiting Assignment", pending_count)

    if st.button("▶️ Run Allocation Algorithm", type="primary", width="stretch"):
        if pending_count == 0:
            st.info("No pending incidents to allocate.")
        else:
            with st.spinner("Matching incidents to nearest available resources..."):
                assignments_made = run_allocation()
            st.success(f"✅ {assignments_made} incident(s) successfully assigned.")
            st.rerun()

    st.markdown("---")
    st.markdown("### Current Assignments")
    assigned_reports = [r for r in st.session_state.reports if r["status"] == "Assigned"]
    if assigned_reports:
        for r in assigned_reports:
            st.success(
                f"**Incident #{r['id']}** ({r['type']}, {urgency_label(r['urgency'])[0]} urgency) "
                f"→ **{r['assigned_to']}** ({r['distance_km']} km away)"
            )
    else:
        st.write("No assignments yet — run the algorithm above.")

    st.markdown("---")
    st.markdown("### Resource Status")
    resources_df = pd.DataFrame(st.session_state.resources)
    st.dataframe(resources_df, width="stretch", hide_index=True)


# ─────────────────────────────────────────────────────────────
# PAGE 5: DASHBOARD
# ─────────────────────────────────────────────────────────────
def render_dashboard():
    st.title("📊 Live Coordination Dashboard")

    if st.button("🔄 Refresh"):
        st.rerun()

    reports = st.session_state.reports
    total = len(reports)
    pending = len([r for r in reports if r["status"] == "Pending"])
    assigned = len([r for r in reports if r["status"] == "Assigned"])
    resolved = len([r for r in reports if r["status"] == "Resolved"])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Incidents", total)
    c2.metric("Pending", pending, delta=None)
    c3.metric("Assigned", assigned)
    c4.metric("Resolved", resolved)

    st.markdown("---")

    if total > 0:
        df = pd.DataFrame(reports)

        col1, col2 = st.columns(2)
        with col1:
            st.markdown("#### Incidents by Type")
            type_counts = df["type"].value_counts()
            st.bar_chart(type_counts)
        with col2:
            st.markdown("#### Incidents by Status")
            status_counts = df["status"].value_counts()
            st.bar_chart(status_counts)

        st.markdown("---")
        st.markdown("### All Incident Reports")

        # Allow manual status update (e.g. marking something Resolved) for demo purposes
        display_df = df[["id", "type", "location", "urgency", "status", "assigned_to", "distance_km", "timestamp"]].copy()
        display_df = display_df.sort_values("urgency", ascending=False)
        st.dataframe(display_df, width="stretch", hide_index=True)

        col_a, col_b = st.columns(2)

        with col_a:
            st.markdown("### Mark an Incident as Resolved")
            unresolved_ids = [r["id"] for r in reports if r["status"] != "Resolved"]
            if unresolved_ids:
                resolve_id = st.selectbox("Select incident ID to resolve", unresolved_ids, key="resolve_select")
                if st.button("✅ Mark Resolved"):
                    for r in st.session_state.reports:
                        if r["id"] == resolve_id:
                            # remember what state it was in, so we can undo this later
                            r["previous_status"] = r["status"]
                            r["status"] = "Resolved"
                            # free up the resource that was assigned to it
                            for res in st.session_state.resources:
                                if res["name"] == r.get("assigned_to"):
                                    res["status"] = "Available"
                    st.success(f"Incident #{resolve_id} marked as resolved.")
                    st.rerun()
            else:
                st.write("No unresolved incidents.")

        with col_b:
            st.markdown("### Undo a Resolved Incident")
            resolved_ids = [r["id"] for r in reports if r["status"] == "Resolved"]
            if resolved_ids:
                unresolve_id = st.selectbox("Select incident ID to unresolve", resolved_ids, key="unresolve_select")
                if st.button("↩️ Unresolve"):
                    for r in st.session_state.reports:
                        if r["id"] == unresolve_id:
                            # restore whatever status it had before being resolved
                            # (falls back to "Pending" if that info isn't available for some reason)
                            restored_status = r.get("previous_status", "Pending")
                            r["status"] = restored_status

                            # if it had a resource assigned, re-deploy that resource too,
                            # but only if that resource hasn't since been assigned elsewhere
                            if restored_status == "Assigned" and r.get("assigned_to"):
                                for res in st.session_state.resources:
                                    if res["name"] == r["assigned_to"] and res["status"] == "Available":
                                        res["status"] = "Deployed"
                    st.success(f"Incident #{unresolve_id} has been unresolved (status restored to its prior state).")
                    st.rerun()
            else:
                st.write("No resolved incidents to unresolve.")
    else:
        st.info("No incidents to display yet. Submit a report or load demo data from the Home page.")


# ─────────────────────────────────────────────────────────────
# PAGE 6: DONOR & FUNDING
# ─────────────────────────────────────────────────────────────
def render_donor_page():
    st.title(DONOR_R["title"])
    st.caption(
        f"{DONOR_R['subtitle']}. Live shortfalls from verified camps. "
        f"Supplies ship to the {DONOR_HUB['name']}; volunteers carry them the last mile."
    )

    df = st.session_state.needs
    df["_left"] = df.apply(donor_still_needed, axis=1)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Items short", int((df["_left"] > 0).sum()))
    m2.metric("Camps", df["camp"].nunique())
    m3.metric("In transit", int(df["transit"].sum()))
    m4.metric("Fully covered", int((df["_left"] == 0).sum()))

    supplies_tab, money_tab = st.tabs(["Send supplies", "Donate money"])

    # -----------------------------------------------------------
    # SUPPLIES
    # -----------------------------------------------------------
    with supplies_tab:
        a, b = st.columns([3, 1])
        a.markdown("#### Amazon relief list")
        a.markdown(
            "The hub's delivery address is already attached to this list. Buy from "
            "it and the parcel ships straight into the camp supply chain. Amazon "
            "marks each item as purchased, so nobody sends duplicates."
        )
        b.write("")
        b.link_button("Open relief list", DONOR_RELIEF_LIST_URL,
                      width="stretch", type="primary")

        open_rows = df[df["_left"] > 0].copy()
        done_rows = df[df["_left"] == 0].copy()

        with st.expander("Ordering on Swiggy Instamart? Copy this list"):
            st.markdown(
                "Instamart's Shopping List lets you paste a list and it builds the "
                "cart. Copy this, tap **Write it** in Instamart, paste it, then use "
                "the address below at checkout."
            )
            st.caption(f"Quick commerce delivers to {DONOR_R['quick_commerce_hub']}, "
                       "not into the flood zone.")
            if open_rows.empty:
                st.info("Nothing outstanding right now.")
            else:
                st.code("\n".join(
                    f"{r['search']} x {donor_packs_needed(int(r['_left']), r['pack'])}"
                    for _, r in open_rows.iterrows()
                ), language=None)

        with st.expander("Delivery address for any store"):
            st.code(
                f"{DONOR_HUB['name']}\n{DONOR_HUB['address']}\n"
                f"{DONOR_HUB['pincode']}\n{DONOR_HUB['contact']}",
                language=None,
            )
            st.caption(DONOR_HUB["note"])

        st.divider()

        if open_rows.empty:
            st.success("Every current request is covered.")
        else:
            open_rows["_k"] = open_rows.apply(donor_urgency, axis=1)
            open_rows = open_rows.sort_values("_k")

            for idx, row in open_rows.iterrows():
                left, req = int(row["_left"]), int(row["required"])
                with st.container(border=True):
                    h, t = st.columns([4, 1])
                    h.markdown(f"### {row['item']}")
                    h.caption(row["camp"])
                    t.markdown(f"**{row['priority'].upper()}**")

                    st.progress(min(int(row["reached"]) / req, 1.0))
                    s1, s2, s3 = st.columns(3)
                    s1.markdown(f"**Required**  \n{req} {row['unit']}")
                    s2.markdown(f"**Reached**  \n{int(row['reached'])} {row['unit']}")
                    s3.markdown(f"**In transit**  \n{int(row['transit'])} {row['unit']}")

                    st.markdown(
                        f"**Still needed: {left} {row['unit']}** "
                        f"(about {donor_packs_needed(left, row['pack'])} "
                        f"x {row['pack']}{row['unit']} packs)"
                    )

                    c1, c2 = st.columns([1, 1])
                    c1.link_button("Buy on Amazon", donor_amazon_link(row),
                                   width="stretch")
                    qty = c2.number_input(
                        f"Quantity ordered ({row['unit']})",
                        min_value=1, max_value=left,
                        value=min(row["pack"], left), key=f"donor_q_{idx}",
                        help="Capped at what is still needed, so nothing is oversupplied.",
                    )
                    if c2.button("Mark as ordered", key=f"donor_b_{idx}",
                                 width="stretch"):
                        st.session_state.needs.at[idx, "transit"] = (
                            int(row["transit"]) + int(qty)
                        )
                        st.success(f"{qty} {row['unit']} of {row['item']} in transit.")
                        st.rerun()

        if not done_rows.empty:
            with st.expander(f"Already covered ({len(done_rows)}) - send something else"):
                for _, row in done_rows.iterrows():
                    st.markdown(f"~~{row['item']}~~ - {row['camp']} - "
                                f"{int(row['required'])} {row['unit']} covered")

    # -----------------------------------------------------------
    # MONEY
    # -----------------------------------------------------------
    with money_tab:
        st.markdown("#### Can't shop? Send money instead.")
        st.markdown(
            "Cash reaches camps faster than parcels and lets coordinators buy "
            "exactly what is short, from local markets."
        )

        amount = st.select_slider(
            "Amount", options=[100, 250, 500, 1000, 2500, 5000], value=500
        )

        lines, leftover = donor_impact_of(amount, df)
        if lines:
            st.markdown(f"**Rs {amount} covers:**")
            for item, units, unit, cost in lines:
                st.markdown(f"- {units} {unit} of {item}  (Rs {cost})")

            rice = next((u for i, u, _, _ in lines if i == "Rice"), 0)
            if rice:
                st.info(
                    f"That is roughly {int(rice / DONOR_RICE_PER_MEAL_KG)} meals. "
                    f"If 100 people each give Rs {amount}, "
                    f"{int(rice * 100 / DONOR_RICE_PER_MEAL_KG):,} meals get served."
                )
        else:
            st.info("Every listed need is already covered.")

        st.caption(
            f"Based on Rs {DONOR_COST['Rice']}/kg rice and {DONOR_RICE_PER_MEAL_KG*1000:.0f}g "
            "per serving, applied to the largest current shortfall. "
            "Figures shown so you can check them."
        )

        st.divider()
        p1, p2 = st.columns(2)

        with p1:
            st.markdown("**Pay by UPI**")
            st.link_button(f"Pay Rs {amount} by UPI", donor_upi_link(amount),
                           width="stretch", type="primary")
            st.caption("Opens GPay, PhonePe or Paytm with the amount filled in. "
                       "Works on a phone; on a laptop use the bank details.")
            st.code(f"UPI ID: {DONOR_NGO['upi_id']}", language=None)

        with p2:
            st.markdown("**Bank transfer**")
            st.code(
                f"Account name : {DONOR_NGO['name']}\n"
                f"Account no   : {DONOR_NGO['account']}\n"
                f"IFSC         : {DONOR_NGO['ifsc']}\n"
                f"Bank         : {DONOR_NGO['bank']}",
                language=None,
            )

        st.warning(
            f"Demo details only - {DONOR_NGO['registration']}. In production these belong "
            "to an NGO verified against its registration records, and every rupee "
            "received is published against the shortfalls above."
        )


# ─────────────────────────────────────────────────────────────
# PAGE 7: NGO PORTAL — login-gated sub-app for NGOs to manage
# camps, file supply requests, and track fulfillment/inventory.
# ─────────────────────────────────────────────────────────────
def ngo_render_login():
    st.title("NGO Relief Portal")
    st.caption("Register your organisation, then log in once an admin approves it.")

    login_tab, register_tab = st.tabs(["Log in", "Register"])

    with login_tab:
        with st.form("ngo_login"):
            ngo_id = st.number_input("NGO ID", min_value=1, step=1,
                                     help="Issued when you registered.")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in", type="primary")

        if submitted:
            ngo = ngo_authenticate_ngo(int(ngo_id), password)

            if ngo is None:
                st.error("That NGO ID and password do not match.")
            elif ngo["status"] != "Approved":
                st.warning(
                    f"**{ngo['ngo_name']}** is registered, but an admin has not "
                    f"approved it yet. Current status: {ngo['status']}."
                )
            else:
                st.session_state.ngo_id = ngo["ngo_id"]
                st.session_state.ngo_name = ngo["ngo_name"]
                st.rerun()

    with register_tab:
        with st.form("ngo_register", clear_on_submit=True):
            col1, col2 = st.columns(2)
            name = col1.text_input("NGO name")
            contact = col2.text_input("Contact person")
            phone = col1.text_input("Phone number")
            email = col2.text_input("Email")
            password = st.text_input("Create password", type="password")
            registered = st.form_submit_button("Register", type="primary")

        if registered:
            missing = [
                label for label, value in [
                    ("NGO name", name), ("Contact person", contact),
                    ("Phone number", phone), ("Email", email),
                    ("Password", password),
                ] if not value.strip()
            ]
            if missing:
                st.error(f"Still needed: {', '.join(missing)}.")
            else:
                new_id = ngo_create_ngo(name, contact, phone, email, password)
                st.success(f"**{name}** is registered.")
                st.info("Save this. You need it to log in — there is no recovery flow.")
                st.code(str(new_id), language=None)
                st.caption("Status: Pending. An admin has to approve you before "
                           "you can log in.")


def ngo_section_camps(ngo_id: int):
    st.subheader("Your camps")
    camps = ngo_list_camps(ngo_id)

    if camps:
        a, b = st.columns(2)
        a.metric("Camps", len(camps))
        b.metric("People sheltered", f"{sum(c['population'] or 0 for c in camps):,}")
        st.dataframe(
            camps, hide_index=True, width="stretch",
            column_config={
                "camp_id": st.column_config.NumberColumn("ID", width="small"),
                "camp_name": "Camp",
                "location": "Location",
                "population": st.column_config.NumberColumn("People", format="%d"),
            },
        )
    else:
        st.info("No camps yet. Register one below.")

    st.divider()
    st.subheader("Register a camp")
    with st.form("ngo_new_camp", clear_on_submit=True):
        col1, col2, col3 = st.columns([2, 2, 1])
        camp_name = col1.text_input("Camp name")
        location = col2.text_input("Location")
        population = col3.number_input("People", min_value=0, step=1)
        if st.form_submit_button("Register camp", type="primary"):
            if not camp_name.strip():
                st.error("Camp name is required.")
            else:
                camp_id = ngo_create_camp(ngo_id, camp_name, location, int(population))
                st.success(f"Registered. Camp ID: **{camp_id}**")
                st.rerun()


def ngo_section_new_request(ngo_id: int):
    st.subheader("Request relief supplies")
    camps = ngo_list_camps(ngo_id)

    if not camps:
        st.warning("Register a camp first — requests are filed against a camp.")
        return

    picked = st.selectbox(
        "Camp", camps,
        format_func=lambda c: f"{c['camp_name']} — {c['location']} (ID {c['camp_id']})",
    )

    st.caption(
        "Add a row per item. Urgency sets the priority score the admin sorts on: "
        + ", ".join(f"{k}={v}" for k, v in NGO_URGENCY_SCORES.items()) + "."
    )

    blank = pd.DataFrame(
        [{"item": "", "quantity": 0, "urgency": "Medium"}]
    )
    edited = st.data_editor(
        blank,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        key="ngo_request_rows",
        column_config={
            "item": st.column_config.TextColumn("Item required", required=True),
            "quantity": st.column_config.NumberColumn(
                "Quantity", min_value=1, step=1, required=True
            ),
            "urgency": st.column_config.SelectboxColumn(
                "Urgency", options=NGO_URGENCY_LEVELS, required=True
            ),
        },
    )

    rows = [
        r for r in edited.to_dict("records")
        if str(r.get("item", "")).strip() and int(r.get("quantity") or 0) > 0
    ]

    if rows:
        preview = sorted(rows, key=lambda r: -NGO_URGENCY_SCORES[r["urgency"]])
        st.caption(
            "Will be filed in this order: "
            + " → ".join(f"{r['item']} ({r['urgency']})" for r in preview)
        )

    if st.button("Submit request", type="primary", disabled=not rows):
        # Ownership is re-checked server-side, not assumed from the selectbox.
        if not ngo_camp_belongs_to(picked["camp_id"], ngo_id):
            st.error("That camp does not belong to your NGO.")
        else:
            count = ngo_create_requests(picked["camp_id"], rows)
            st.success(
                f"{count} request{'s' if count != 1 else ''} filed for "
                f"**{picked['camp_name']}**. Status: Pending admin approval."
            )


def ngo_section_my_requests(ngo_id: int):
    st.subheader("Your requests")
    requests = ngo_list_requests(ngo_id)

    if not requests:
        st.info("No requests filed yet.")
        return

    open_shortfall = sum(r["shortage"] for r in requests if r["shortage"] > 0)
    a, b, c = st.columns(3)
    a.metric("Requests", len(requests))
    b.metric("Still short", f"{open_shortfall:,} units")
    c.metric("Critical open",
             sum(1 for r in requests
                 if r["urgency"] == "Critical" and r["shortage"] > 0))

    statuses = sorted({r["status"] for r in requests})
    chosen = st.multiselect("Filter by status", statuses, default=statuses)
    shown = [r for r in requests if r["status"] in chosen]

    st.dataframe(
        shown, hide_index=True, width="stretch",
        column_config={
            "request_id": st.column_config.NumberColumn("ID", width="small"),
            "camp_name": "Camp",
            "item": "Item",
            "quantity_required": st.column_config.NumberColumn("Needed"),
            "quantity_received": st.column_config.NumberColumn("Received"),
            "shortage": st.column_config.NumberColumn("Short"),
            "fulfilled": st.column_config.ProgressColumn(
                "Fulfilled", min_value=0.0, max_value=1.0, format="%.0f%%"
            ),
            "urgency": "Urgency",
            "status": "Status",
            "request_time": st.column_config.TextColumn("Filed"),
        },
    )
    st.caption("Sorted by priority score, highest urgency first — the same "
               "order the admin queue uses.")


def ngo_section_inventory(ngo_id: int):
    st.subheader("Inventory on hand")
    inventory = ngo_list_inventory(ngo_id)

    if not inventory:
        st.info("No inventory recorded yet. Stock appears here once deliveries "
                "are confirmed against your camps.")
        return

    st.dataframe(
        inventory, hide_index=True, width="stretch",
        column_config={
            "camp_name": "Camp",
            "item": "Item",
            "quantity_available": st.column_config.NumberColumn("Available"),
        },
    )


def render_ngo_portal_page():
    """Login-gated NGO sub-app: register/log in, then manage camps,
    file supply requests, and check fulfillment/inventory."""
    if st.session_state.ngo_id is None:
        ngo_render_login()
        return

    ngo_id = st.session_state.ngo_id

    with st.sidebar:
        st.divider()
        st.markdown(f"**NGO Portal — {st.session_state.ngo_name}**")
        st.caption(f"NGO ID {ngo_id}")
        if st.button("Log out of NGO Portal", width="stretch"):
            st.session_state.ngo_id = None
            st.session_state.ngo_name = None
            st.rerun()
        ngo_section = st.radio(
            "NGO Portal — go to",
            ["Camps", "Request supplies", "My requests", "Inventory"],
        )

    st.title("NGO Relief Portal")

    if ngo_section == "Camps":
        ngo_section_camps(ngo_id)
    elif ngo_section == "Request supplies":
        ngo_section_new_request(ngo_id)
    elif ngo_section == "My requests":
        ngo_section_my_requests(ngo_id)
    else:
        ngo_section_inventory(ngo_id)


# ─────────────────────────────────────────────────────────────
# PAGE 7b: NGO PORTAL — ADMIN OVERSIGHT VIEW
#
# An admin who has not logged in as a specific NGO sees any NGO's camps,
# requests, and stock, read only. Filing a request stays with the NGO
# that owns the camp: an approval trail is worthless if the approver can
# also raise the thing being approved.
# ─────────────────────────────────────────────────────────────
def render_ngo_portal_admin_view():
    st.title("NGO Relief Portal")
    st.caption("Admin oversight — read only. Pick an organisation to inspect.")

    approved = admin_list_ngos("Approved")

    if not approved:
        st.info("No approved NGOs yet. Approve one in the Admin Console and it "
                "will appear here.")
        with st.expander("Log in as an NGO instead"):
            ngo_render_login()
        return

    picked = st.selectbox(
        "Organisation", approved,
        format_func=lambda n: f"{n['ngo_name']} (ID {n['ngo_id']})",
        key="admin_ngo_picker",
    )
    ngo_id = picked["ngo_id"]

    camps = ngo_list_camps(ngo_id)
    requests = ngo_list_requests(ngo_id)
    inventory = ngo_list_inventory(ngo_id)

    a, b, c = st.columns(3)
    a.metric("Camps", len(camps))
    b.metric("People sheltered", f"{sum(x['population'] or 0 for x in camps):,}")
    c.metric("Open shortfall",
             f"{sum(r['shortage'] for r in requests if r['shortage'] > 0):,} units")

    camps_tab, req_tab, inv_tab = st.tabs(["Camps", "Requests", "Inventory"])

    with camps_tab:
        if camps:
            st.dataframe(
                camps, hide_index=True, width="stretch",
                column_config={
                    "camp_id": st.column_config.NumberColumn("ID", width="small"),
                    "camp_name": "Camp",
                    "location": "Location",
                    "population": st.column_config.NumberColumn("People", format="%d"),
                },
            )
        else:
            st.info("This organisation has not registered a camp yet.")

    with req_tab:
        if requests:
            st.dataframe(
                requests, hide_index=True, width="stretch",
                column_config={
                    "request_id": st.column_config.NumberColumn("ID", width="small"),
                    "camp_name": "Camp",
                    "item": "Item",
                    "quantity_required": st.column_config.NumberColumn("Needed"),
                    "quantity_received": st.column_config.NumberColumn("Received"),
                    "shortage": st.column_config.NumberColumn("Short"),
                    "fulfilled": st.column_config.ProgressColumn(
                        "Fulfilled", min_value=0.0, max_value=1.0, format="%.0f%%"
                    ),
                    "urgency": "Urgency",
                    "status": "Status",
                    "request_time": st.column_config.TextColumn("Filed"),
                },
            )
            st.caption("Approve or reject these in the Admin Console.")
        else:
            st.info("This organisation has not filed a request yet.")

    with inv_tab:
        if inventory:
            st.dataframe(
                inventory, hide_index=True, width="stretch",
                column_config={
                    "camp_name": "Camp",
                    "item": "Item",
                    "quantity_available": st.column_config.NumberColumn("Available"),
                },
            )
        else:
            st.info("No stock recorded against this organisation's camps.")

    st.divider()
    with st.expander("Log in as an NGO instead"):
        st.caption("Registering camps and filing requests needs that "
                   "organisation's own NGO ID and password.")
        ngo_render_login()


def render_ngo_portal_router():
    """
    NGO Portal entry point.

    An NGO already logged in gets the original portal, unchanged. An admin
    who is not logged in as an NGO gets the read-only oversight view.
    Everyone else gets the NGO login screen — which has to stay open, or
    no new organisation could ever register.
    """
    if st.session_state.ngo_id is None and st.session_state.is_admin:
        render_ngo_portal_admin_view()
    else:
        render_ngo_portal_page()


# ─────────────────────────────────────────────────────────────
# PAGE 8: ADMIN CONSOLE — the admin CLI, rebuilt as a page.
# Menu groups map to tabs: NGO management, request management,
# monitoring.
# ─────────────────────────────────────────────────────────────
def admin_tab_ngos():
    st.subheader("NGO registrations")

    ngos = admin_list_ngos()
    if not ngos:
        st.info("No NGOs have registered yet. They sign up on the NGO Portal.")
        return

    st.dataframe(
        ngos, hide_index=True, width="stretch",
        column_config={
            "ngo_id": st.column_config.NumberColumn("ID", width="small"),
            "ngo_name": "Organisation",
            "contact_person": "Contact person",
            "phone": "Phone",
            "email": "Email",
            "status": "Status",
        },
    )

    st.divider()
    st.subheader("Waiting for approval")

    pending = admin_list_ngos("Pending")
    if not pending:
        st.success("Nothing waiting. Every registration has been decided.")
        return

    st.caption("Approving an NGO is what lets it log in. Until then its login "
               "is refused even with the right password.")

    picked = st.selectbox(
        "Organisation", pending,
        format_func=lambda n: (f"#{n['ngo_id']} — {n['ngo_name']} "
                               f"({n['contact_person']}, {n['phone']})"),
        key="admin_ngo_decide",
    )

    st.markdown(
        f"**{picked['ngo_name']}**  \n"
        f"Contact: {picked['contact_person']}  \n"
        f"Phone: {picked['phone']}  \n"
        f"Email: {picked['email'] or '—'}"
    )

    a, b, _ = st.columns([1, 1, 3])
    if a.button("Approve", type="primary", width="stretch",
                key="admin_ngo_approve"):
        if admin_set_ngo_status(picked["ngo_id"], "Approved"):
            st.success(f"{picked['ngo_name']} approved. It can log in now.")
            st.rerun()
        else:
            st.warning("Already decided by someone else. Reloading.")
            st.rerun()

    if b.button("Reject", width="stretch", key="admin_ngo_reject"):
        if admin_set_ngo_status(picked["ngo_id"], "Rejected"):
            st.success(f"{picked['ngo_name']} rejected.")
            st.rerun()
        else:
            st.warning("Already decided by someone else. Reloading.")
            st.rerun()


def admin_tab_requests():
    st.subheader("Approval queue")

    pending = admin_list_pending_requests()

    if pending:
        st.caption("Highest priority score first — Critical=4, High=3, "
                   "Medium=2, Low=1.")
        st.dataframe(
            pending, hide_index=True, width="stretch",
            column_config={
                "request_id": st.column_config.NumberColumn("ID", width="small"),
                "ngo_name": "Organisation",
                "camp_name": "Camp",
                "location": "Location",
                "item": "Item",
                "quantity_required": st.column_config.NumberColumn("Needed"),
                "urgency": "Urgency",
                "priority_score": st.column_config.NumberColumn("Score", format="%d"),
                "request_time": st.column_config.TextColumn("Filed"),
            },
        )

        picked = st.selectbox(
            "Request", pending,
            format_func=lambda r: (f"#{r['request_id']} — {r['item']} x"
                                   f"{r['quantity_required']} for "
                                   f"{r['camp_name']} ({r['urgency']})"),
            key="admin_req_decide",
        )

        a, b, _ = st.columns([1, 1, 3])
        if a.button("Approve", type="primary", width="stretch",
                    key="admin_req_approve"):
            if admin_set_request_status(picked["request_id"], "Approved"):
                st.success(f"Request #{picked['request_id']} approved.")
                st.rerun()
            else:
                st.warning("Already decided by someone else. Reloading.")
                st.rerun()

        if b.button("Reject", width="stretch", key="admin_req_reject"):
            if admin_set_request_status(picked["request_id"], "Rejected"):
                st.success(f"Request #{picked['request_id']} rejected.")
                st.rerun()
            else:
                st.warning("Already decided by someone else. Reloading.")
                st.rerun()
    else:
        st.success("Nothing waiting. Every request has been decided.")

    st.divider()
    st.subheader("Every request")

    everything = admin_list_all_requests()
    if not everything:
        st.info("No requests have been filed yet.")
        return

    statuses = sorted({r["status"] for r in everything})
    chosen = st.multiselect("Filter by status", statuses, default=statuses,
                            key="admin_req_filter")
    shown = [r for r in everything if r["status"] in chosen]

    st.dataframe(
        shown, hide_index=True, width="stretch",
        column_config={
            "request_id": st.column_config.NumberColumn("ID", width="small"),
            "ngo_name": "Organisation",
            "camp_name": "Camp",
            "item": "Item",
            "quantity_required": st.column_config.NumberColumn("Needed"),
            "quantity_received": st.column_config.NumberColumn("Received"),
            "shortage": st.column_config.NumberColumn("Short"),
            "urgency": "Urgency",
            "status": "Status",
        },
    )


def admin_tab_monitoring():
    camps_tab, don_tab, veh_tab, del_tab, inv_tab = st.tabs(
        ["Camps", "Donations", "Vehicles", "Deliveries", "Inventory"]
    )

    with camps_tab:
        camps = admin_list_camps()
        if camps:
            a, b = st.columns(2)
            a.metric("Camps", len(camps))
            b.metric("People sheltered",
                     f"{sum(c['population'] or 0 for c in camps):,}")
            st.dataframe(
                camps, hide_index=True, width="stretch",
                column_config={
                    "camp_id": st.column_config.NumberColumn("ID", width="small"),
                    "camp_name": "Camp",
                    "location": "Location",
                    "population": st.column_config.NumberColumn("People", format="%d"),
                    "ngo_name": "Run by",
                },
            )
        else:
            st.info("No camps registered. NGOs add them from the NGO Portal.")

    with don_tab:
        donations = admin_list_donations()
        if donations:
            st.dataframe(
                donations, hide_index=True, width="stretch",
                column_config={
                    "donation_id": st.column_config.NumberColumn("ID", width="small"),
                    "donor_name": "Donor",
                    "item": "Item",
                    "quantity": st.column_config.NumberColumn("Quantity"),
                    "status": "Status",
                },
            )
        else:
            st.info("No donations recorded. The Donor & Funding page tracks "
                    "pledges in the browser session only — nothing writes to "
                    "the donations table yet.")

    with veh_tab:
        vehicles = admin_list_vehicles()
        if vehicles:
            st.dataframe(
                vehicles, hide_index=True, width="stretch",
                column_config={
                    "vehicle_id": st.column_config.NumberColumn("ID", width="small"),
                    "vehicle_number": "Number",
                    "capacity": st.column_config.NumberColumn("Capacity"),
                    "current_location": "Location",
                    "availability": "Availability",
                },
            )
        else:
            st.info("No vehicles registered. Nothing in the app writes to the "
                    "vehicles table yet — add rows directly to the database "
                    "to see them here.")

    with del_tab:
        deliveries = admin_list_deliveries()
        if deliveries:
            st.dataframe(
                deliveries, hide_index=True, width="stretch",
                column_config={
                    "delivery_id": st.column_config.NumberColumn("ID", width="small"),
                    "camp_name": "Camp",
                    "vehicle_number": "Vehicle",
                    "status": "Status",
                    "qr_code": "QR code",
                },
            )
        else:
            st.info("No deliveries recorded. Deliveries are created against a "
                    "donation, and nothing writes donations yet.")

    with inv_tab:
        inventory = admin_list_inventory()
        if inventory:
            st.dataframe(
                inventory, hide_index=True, width="stretch",
                column_config={
                    "camp_name": "Camp",
                    "ngo_name": "Run by",
                    "item": "Item",
                    "quantity_available": st.column_config.NumberColumn("Available"),
                },
            )
        else:
            st.info("No stock recorded against any camp yet.")


def render_admin_console():
    st.title("🔐 Admin Console")
    st.caption("Approve organisations and their supply requests, and watch "
               "camps, deliveries, and stock across every NGO.")

    counts = admin_queue_counts()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("NGOs awaiting approval", counts["ngos_pending"])
    c2.metric("Requests awaiting approval", counts["requests_pending"])
    c3.metric("Approved NGOs", counts["ngos_approved"])
    c4.metric("Registered camps", counts["camps_total"])

    st.markdown("---")

    ngo_tab, req_tab, mon_tab = st.tabs(
        ["NGO management", "Request management", "Monitoring"]
    )

    with ngo_tab:
        admin_tab_ngos()
    with req_tab:
        admin_tab_requests()
    with mon_tab:
        admin_tab_monitoring()


# ─────────────────────────────────────────────────────────────
# MAIN APP ROUTER
# ─────────────────────────────────────────────────────────────
def main():
    init_session_state()
    init_donor_session_state()
    init_ngo_session_state()
    init_admin_session_state()
    ngo_init_db()
    page = render_sidebar()

    # Admin-only pages stop here unless the visitor has signed in. The page
    # function is never called, so its data never reaches the browser.
    if PAGE_ACCESS.get(page) == "admin" and not require_admin(page):
        return

    if page == "🏠 Home":
        render_home()
    elif page == "📝 Report Incident":
        render_report_form()
    elif page == "🗺️ Live Map":
        render_map()
    elif page == "⚙️ Resource Allocation":
        render_allocation()
    elif page == "📊 Dashboard":
        render_dashboard()
    elif page == "💰 Donor & Funding":
        render_donor_page()
    elif page == "🏢 NGO Portal":
        render_ngo_portal_router()
    elif page == "🔐 Admin Console":
        render_admin_console()


if __name__ == "__main__":
    main()