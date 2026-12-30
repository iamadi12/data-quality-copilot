"""Make a synthetic order file with planted mistakes, and record where each one is."""
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
CITIES = ["Pune", "Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Chennai"]
CATEGORIES = {"Books": 400, "Electronics": 9000, "Fashion": 1500, "Grocery": 600, "Home": 2500}
STATUS = ["Delivered", "Shipped", "Cancelled", "Returned"]


def main(rows: int = 3000, seed: int = 7) -> None:
    rnd = random.Random(seed)
    data, planted = [], {}
    for i in range(1, rows + 1):
        category = rnd.choice(list(CATEGORIES))
        price = round(CATEGORIES[category] * rnd.uniform(0.4, 1.8), 2)
        qty = rnd.choices([1, 2, 3, 4], [60, 25, 10, 5])[0]
        ordered = date(2026, 1, 1) + timedelta(days=rnd.randrange(330))
        data.append({
            "order_id": f"ORD-{100000 + i}", "order_date": ordered.isoformat(),
            "ship_date": (ordered + timedelta(days=rnd.randint(1, 6))).isoformat(),
            "customer_email": f"user{rnd.randrange(900)}@example.com", "city": rnd.choice(CITIES),
            "category": category, "status": rnd.choices(STATUS, [75, 12, 8, 5])[0],
            "quantity": str(qty), "unit_price": f"{price:.2f}", "order_amount": f"{price * qty:.2f}",
        })

    def plant(name: str, count: int, change) -> None:
        free = [i for i in range(1, rows) if i + 1 not in planted]
        for i in rnd.sample(free, count):
            change(data[i], i)
            planted[i + 1] = name

    plant("repeated order id", 18, lambda r, i: r.update(order_id=data[0]["order_id"]))
    plant("missing email", 25, lambda r, i: r.update(customer_email=""))
    plant("broken email", 15, lambda r, i: r.update(customer_email="user_at_example.com"))
    plant("negative quantity", 12, lambda r, i: r.update(quantity="-1"))
    plant("text in price", 10, lambda r, i: r.update(unit_price="call us"))
    plant("future order date", 8, lambda r, i: r.update(order_date="2062-03-14", ship_date="2062-03-16"))
    plant("unknown status", 9, lambda r, i: r.update(status="Dlvrd"))
    plant("misspelt city", 11, lambda r, i: r.update(city="Banglore"))
    # These two need knowledge of more than one column, or of normal prices.
    plant("shipped before ordered", 10, lambda r, i: r.update(ship_date="2025-12-01"))
    plant("amount 100x too high", 6, lambda r, i: r.update(order_amount=f"{float(r['order_amount']) * 100:.2f}"))

    with open(HERE / "orders.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(data)
    (HERE / "orders_truth.json").write_text(json.dumps(planted, indent=0))


if __name__ == "__main__":
    main()
