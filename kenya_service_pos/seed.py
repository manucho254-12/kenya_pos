"""Load sample services and products:  python seed.py salon|carwash|laundry|repair"""
import sys

import db

SAMPLES = {
    "salon": [
        ("service", "Gents haircut", "Barber", 300, 30, 30),
        ("service", "Beard trim", "Barber", 150, 10, 15),
        ("service", "Ladies wash and blow dry", "Salon", 800, 120, 60),
        ("service", "Knotless braids", "Salon", 2500, 400, 240),
        ("service", "Gel manicure", "Nails", 1200, 250, 60),
        ("product", "Hair food 250ml", "Retail", 450, 280, 0),
        ("product", "Braiding hair", "Retail", 250, 160, 0),
    ],
    "carwash": [
        ("service", "Saloon car wash", "Car wash", 300, 40, 30),
        ("service", "SUV wash", "Car wash", 400, 60, 40),
        ("service", "Motorbike wash", "Car wash", 100, 15, 15),
        ("service", "Engine wash", "Detailing", 500, 100, 30),
        ("service", "Full detailing", "Detailing", 4500, 900, 240),
        ("product", "Air freshener", "Retail", 200, 110, 0),
    ],
    "laundry": [
        ("service", "Wash and fold (per kg)", "Laundry", 150, 40, 1440),
        ("service", "Duvet cleaning", "Laundry", 600, 180, 1440),
        ("service", "Suit dry cleaning", "Dry cleaning", 700, 250, 1440),
        ("service", "Carpet cleaning", "Home", 1500, 400, 2880),
        ("service", "Shirt ironing", "Ironing", 60, 10, 60),
    ],
    "repair": [
        ("service", "Phone screen fitting", "Phones", 1000, 0, 60),
        ("service", "Battery replacement", "Phones", 500, 0, 30),
        ("service", "Laptop software install", "Computers", 1500, 0, 120),
        ("service", "Diagnosis fee", "General", 300, 0, 30),
        ("product", "Phone charger", "Accessories", 600, 320, 0),
        ("product", "Screen protector", "Accessories", 250, 80, 0),
    ],
}


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else ""
    if kind not in SAMPLES:
        sys.exit("Usage: python seed.py " + "|".join(SAMPLES))
    db.init_schema()
    conn = db.connect()
    added = 0
    with conn.cursor() as cur:
        for item_type, name, category, price, cost, minutes in SAMPLES[kind]:
            cur.execute("SELECT id FROM items WHERE name=%s", (name,))
            if cur.fetchone():
                continue
            cur.execute(
                "INSERT INTO items (kind, name, category, price, cost, duration_minutes, "
                "reorder_level) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (item_type, name, category, price, cost, minutes,
                 5 if item_type == "product" else 0))
            added += 1
    conn.commit()
    conn.close()
    print(f"Added {added} items. Add product stock on the Stock page.")


if __name__ == "__main__":
    main()
