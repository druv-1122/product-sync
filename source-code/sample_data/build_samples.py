"""Rebuilds the sample input files used in the demo and the tests.

The catalogue is a 25-row slice of the product sheet (the products the farmer extract refers to,
plus neighbours that make matching non-trivial). The farmer file has the nine lines of the extract.
Run:  python sample_data/build_samples.py
"""
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font

HERE = Path(__file__).parent

CATALOGUE_HEADER = ["product_id", "parent_product_name", "child_product_name", "item_code",
                    "price", "mrp_price", "stock", "quantity", "unit", "type",
                    "Category", "Sub-category", "Brand", "Status"]

# product_id, parent name, child name, item_code, price, mrp, stock, qty, unit, type, sub-category
_ROWS = [
    ("11", "Drumstick - Natural", "ढाई सौ ग्राम", 11000, 39, 40, 4, 250, "gm", "child_product", "Vegetables"),
    ("22", "Rose Apple/Panneer - Natural", "आधा किलो", 22000, 145, 150, 0, 500, "gm", "child_product", "Fruits"),
    ("23", "Rose Apple/Panneer - Natural", "एक किलो", 22001, 279, 300, 10, 1, "kg", "child_product", "Fruits"),
    ("31", "Bottle Gourd/Lauki/ (Long)", "Approx 500 - 600 gm", 22002, 39, 40, 0, 1, "Piece", "child_product", "Vegetables"),
    ("4", "Water Apple - Natural", "Red", 22003, 45, 50, 1, 500, "gm", "child_product", "Fruits"),
    ("5", "Palak / Spinach - Natural", "-", 22004, 29, 30, 990, 1, "Bundle", "simple_product", "Leafy Vegetables"),
    ("6", "Banana Flower", None, 22005, 27, 29, 1, 1, "Piece", "child_product", "Vegetables"),
    ("MjI2", "Karpooravalli Banana - Natural", "आधा किलो", 22006, 59, 65, 6, 500, "gm", "child_product", "Fruits"),
    ("MTgz", "Local Avocado (Butter Fruit) - Natural", "आधा किलो", 22007, 139, 140, 3, 500, "gm", "child_product", "Fruits"),
    ("MTg1", "Guava - Safeda (Prayagraj/Allahabad) - Natural", "एक किलो", 22008, 110, 110, 10, 1, "kg", "child_product", "Fruits"),
    ("Njcw", "Parsley - (Day After Delivery)", None, 22009, 49, 50, 1, 1, "Bundle", "child_product", "Salads"),
    ("MTIyMw==", "Ridge Gourd/Jhingi", "450-550 gm", 22010, 49, 50, 0, 500, "gm", "child_product", "Vegetables"),
    ("9", "Broccoli - Natural", "300-400 gm", 22011, 65, 65, 0, 350, "gm", "child_product", "Vegetables"),
    ("MTIyOA==", "Red Capsicum - Natural", "ढाई सौ", 22012, 65, 65, 0, 250, "gm", "child_product", "Salads"),
    ("MTIyOQ==", "Red Capsicum - Natural", "आधा किलो", 22013, 125, 130, 2, 500, "gm", "child_product", "Salads"),
    ("0x4r", "Yellow Capsicum - Natural", "ढाई सौ ग्राम", 22014, 69, 70, 0, 250, "gm", "child_product", "Salads"),
    ("10", "Yellow Capsicum - Natural", "450-550 gm", 22015, 125, 130, 2, 500, "gm", "child_product", "Salads"),
    ("111", "Papaya", "950 - 1050 gm", 22016, 55, 55, 3, 1, "Piece", "child_product", "Fruits"),
    ("12", "Sapota (Cricket Ball)", "950-1050gm", 22017, 105, 110, 0, 1, "kg", "child_product", "Fruits"),
    ("13", "Sapota (Cricket Ball)", "450-550 gm", 22018, 55, 55, 0, 500, "gm", "child_product", "Fruits"),
    ("14", "Elephant Foot Yam - Natural", "650-750gm", 22019, 85, 90, 1, 700, "gm", "child_product", "Vegetables"),
    ("15", "Raw Banana (For Curry) - Natural", "एक", 22020, 25, 25, 1, 1, "Piece", "child_product", "Vegetables"),
    ("16", "Thai Guava", "450 - 550 gm", 22021, 75, 80, 6, 500, "gm", "child_product", "Fruits"),
    ("17", "Malbar Spinach - Natural", "-", 22022, 26, 29, 102, 1, "Bundle", "simple_product", "Leafy Vegetables"),
    ("18", "Fresh Bay Leaf / Tej Patta (Pulav Leaf)", "-", 22023, 35, 35, 2, 1, "gm", "simple_product", "Leafy Vegetables"),
]


def build_catalogue(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Products"
    ws.append(CATALOGUE_HEADER)
    for pid, name, child, code, price, mrp, stock, qty, unit, typ, sub in _ROWS:
        # product_id is stored as text on purpose: ids like "0x4r" and "MTIyMw==" are not numbers
        ws.append([pid, name, child, code, price, mrp, stock, qty, unit, typ,
                   "Veggies & Fruits", sub, "Sudh Desi", "Enabled"])
    for c in ws[1]:
        c.font = Font(bold=True)
    wb.save(path)


FARMER_HEADER = ["Product name", "Product Category", "Ordered Quantity", "Delivered Qnty", "Unit", "Cost Price",
                 "Pack Size", "Count of Pack", "Sale Price", "MRP"]

# The nine lines of the Farmer Extract provided with the assignment
# (name, category, ordered, delivered, unit, cost price, pack size, sale price, MRP)
_FARMER = [
    ("Cauliflower, 1 pc", "Vegetables", 4, 4, "Piece", 38, 1, 55, 55),
    ("Palak", "Leafy Vegetables", 50, 45, "Bundle", 25, 1, 29, 30),
    ("Yellow Capsicum", "Vegetables", 2, 2, "kg", 150, 0.25, 55, 55),
    ("Lettuce Green", "Salads", 2, 2, "Bundle", 33, 1, 45, 45),
    ("Mint Leaves", "Leafy Vegetables", 2, 2, "Bundle", 23, 1, 35, 35),
    ("Raw Banana", "Vegetables", 5, 4, "Piece", 16, 1, 21, 25),
    ("Papaya", "Fruits", 5, 5, "kg", 45, 1, 55, 55),
    ("Beetroot Ooty", "Vegetables", 1.5, 1.5, "kg", 90, 0.5, 59, 60),
    ("Rose Apple", "Fruits", 2, 2, "kg", 150, 0.25, 45, 50),
]


def build_farmer_demo(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Product Orders"
    ws.append(FARMER_HEADER)
    for i, (n, c, o, d, u, cost, pack, sp, mrp) in enumerate(_FARMER, start=2):
        ws.append([n, c, o, d, u, cost, pack, f"=D{i}/G{i}", sp, mrp])     # Count of Pack = Delivered / Pack Size
    for c in ws[1]:
        c.font = Font(bold=True)
    wb.save(path)


if __name__ == "__main__":
    build_catalogue(HERE / "product_catalogue.xlsx")
    build_farmer_demo(HERE / "farmer_extract_demo.xlsx")
    print("written to", HERE)
