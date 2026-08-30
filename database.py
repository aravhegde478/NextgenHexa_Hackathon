import sqlite3

DATABASE_NAME = "disaster_relief.db"


# ==========================================
# DATABASE CONNECTION
# ==========================================

def connect_database():

    conn = sqlite3.connect(DATABASE_NAME)

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# ==========================================
# CREATE DATABASE
# ==========================================

def create_database():

    conn = connect_database()
    cursor = conn.cursor()

    # ==========================================
    # 1. NGOs
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ngos (

            ngo_id INTEGER PRIMARY KEY AUTOINCREMENT,

            ngo_name TEXT NOT NULL,

            contact_person TEXT NOT NULL,

            phone TEXT NOT NULL,

            email TEXT,

            password TEXT NOT NULL,

            status TEXT DEFAULT 'Pending'
        )
    """)


    # ==========================================
    # 2. CAMPS
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS camps (

            camp_id INTEGER PRIMARY KEY AUTOINCREMENT,

            camp_name TEXT NOT NULL,

            location TEXT NOT NULL,

            population INTEGER DEFAULT 0,

            ngo_id INTEGER NOT NULL,

            FOREIGN KEY (ngo_id)
            REFERENCES ngos(ngo_id)
        )
    """)


    # ==========================================
    # 3. RELIEF REQUESTS
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS requests (

            request_id INTEGER PRIMARY KEY AUTOINCREMENT,

            camp_id INTEGER NOT NULL,

            item TEXT NOT NULL,

            quantity_required INTEGER NOT NULL,

            quantity_received INTEGER DEFAULT 0,

            urgency TEXT NOT NULL,

            priority_score REAL DEFAULT 0,

            request_time TEXT NOT NULL,

            status TEXT DEFAULT 'Pending',

            FOREIGN KEY (camp_id)
            REFERENCES camps(camp_id)
        )
    """)


    # ==========================================
    # 4. DONORS
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS donors (

            donor_id INTEGER PRIMARY KEY AUTOINCREMENT,

            name TEXT NOT NULL,

            location TEXT,

            contact TEXT
        )
    """)


    # ==========================================
    # 5. DONATIONS
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS donations (

            donation_id INTEGER PRIMARY KEY AUTOINCREMENT,

            donor_id INTEGER NOT NULL,

            request_id INTEGER NOT NULL,

            item TEXT NOT NULL,

            quantity INTEGER NOT NULL,

            status TEXT DEFAULT 'Pledged',

            FOREIGN KEY (donor_id)
            REFERENCES donors(donor_id),

            FOREIGN KEY (request_id)
            REFERENCES requests(request_id)
        )
    """)


    # ==========================================
    # 6. VEHICLES
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS vehicles (

            vehicle_id INTEGER PRIMARY KEY AUTOINCREMENT,

            vehicle_number TEXT NOT NULL,

            capacity REAL NOT NULL,

            current_location TEXT,

            availability TEXT DEFAULT 'Available'
        )
    """)


    # ==========================================
    # 7. DELIVERIES
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS deliveries (

            delivery_id INTEGER PRIMARY KEY AUTOINCREMENT,

            donation_id INTEGER NOT NULL,

            vehicle_id INTEGER,

            camp_id INTEGER NOT NULL,

            status TEXT DEFAULT 'Preparing',

            qr_code TEXT,

            FOREIGN KEY (donation_id)
            REFERENCES donations(donation_id),

            FOREIGN KEY (vehicle_id)
            REFERENCES vehicles(vehicle_id),

            FOREIGN KEY (camp_id)
            REFERENCES camps(camp_id)
        )
    """)


    # ==========================================
    # 8. INVENTORY
    # ==========================================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS inventory (

            inventory_id INTEGER PRIMARY KEY AUTOINCREMENT,

            camp_id INTEGER NOT NULL,

            item TEXT NOT NULL,

            quantity_available INTEGER DEFAULT 0,

            FOREIGN KEY (camp_id)
            REFERENCES camps(camp_id)
        )
    """)


    conn.commit()
    conn.close()

    print("Database created successfully!")


# ==========================================
# RUN DATABASE
# ==========================================

if __name__ == "__main__":

    create_database()
