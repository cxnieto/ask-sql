"""Builds the demo database: an invented hardware store. The same seed always gives the same data."""

from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

PRIVATE = ("customers.email", "customers.phone")
CITIES = ["Ciudad de Panamá", "Colón", "David", "Santiago", "Chitré", "La Chorrera"]
FIRST = "Ana Luis Marta Carlos Elena Jorge Sofía Pedro Lucía Diego Carmen Raúl Irene Tomás Julia Óscar".split()
LAST = "Ruiz Vega Soto Castillo Pinto Morales Ríos Herrera Batista Quintero Ortega Navarro".split()
PRODUCTS = [
    ("Martillo", "Herramientas", 12.50),
    ("Taladro inalámbrico", "Herramientas", 89.90),
    ("Destornillador", "Herramientas", 4.75),
    ("Sierra circular", "Herramientas", 134.00),
    ("Llave inglesa", "Herramientas", 15.20),
    ("Pintura blanca 1 gal", "Pinturas", 22.40),
    ("Pintura azul 1 gal", "Pinturas", 24.10),
    ("Brocha 3 pulgadas", "Pinturas", 3.60),
    ("Rodillo", "Pinturas", 6.90),
    ("Cable eléctrico 10 m", "Electricidad", 18.30),
    ("Bombillo LED", "Electricidad", 2.95),
    ("Interruptor", "Electricidad", 3.40),
    ("Tomacorriente", "Electricidad", 4.10),
    ("Tubo PVC 3 m", "Plomería", 7.80),
    ("Llave de paso", "Plomería", 9.95),
    ("Cinta de teflón", "Plomería", 0.85),
    ("Inodoro", "Plomería", 119.00),
    ("Manguera 15 m", "Jardín", 21.75),
    ("Pala", "Jardín", 17.60),
    ("Tijera de podar", "Jardín", 14.25),
]
SCHEMA = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL, email TEXT, phone TEXT, joined TEXT NOT NULL
);
CREATE TABLE products (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, price REAL NOT NULL, stock INTEGER NOT NULL
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
    ordered_at TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE order_items (
    order_id INTEGER NOT NULL REFERENCES orders(id), product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL, unit_price REAL NOT NULL, PRIMARY KEY (order_id, product_id)
);
"""


def build(path: str | Path, seed: int = 5) -> Path:
    path = Path(path)
    path.unlink(missing_ok=True)
    rng = random.Random(seed)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    names = [f"{a} {b}" for a in FIRST for b in LAST]
    for i, name in enumerate(rng.sample(names, 60), 1):
        joined = date(2023, 1, 1) + timedelta(days=rng.randrange(900))
        user = name.lower().replace(" ", ".")
        row = (i, name, rng.choice(CITIES), f"{user}@example.com", f"6{rng.randrange(10**7):07}", joined.isoformat())
        db.execute("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?)", row)
    for i, (name, category, price) in enumerate(PRODUCTS, 1):
        stock = 0 if name in ("Sierra circular", "Pala") else rng.randrange(1, 120)
        db.execute("INSERT INTO products VALUES (?, ?, ?, ?, ?)", (i, name, category, price, stock))
    for i in range(1, 401):
        customer = rng.randrange(1, 55)
        day = date(2024, 1, 1) + timedelta(days=rng.randrange(730))
        status = rng.choices(["entregado", "pendiente", "cancelado"], [80, 12, 8])[0]
        db.execute("INSERT INTO orders VALUES (?, ?, ?, ?)", (i, customer, day.isoformat(), status))
        for product in rng.sample(range(1, len(PRODUCTS) + 1), rng.randint(1, 4)):
            price = round(PRODUCTS[product - 1][2] * rng.choice([1, 1, 1, 0.9]), 2)
            db.execute("INSERT INTO order_items VALUES (?, ?, ?, ?)", (i, product, rng.randint(1, 8), price))
    db.commit()
    db.close()
    return path


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else "shop.db"))
