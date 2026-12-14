"""Wildberries response JSON normalization for the persistent browser parser."""

def parse_payload(data):
    products = data.get("data", {}).get("products", [])
    result = []
    for product in products:
        card_id = product.get("id") or product.get("root")
        sizes = product.get("sizes") or []
        price = None
        if sizes:
            p = sizes[0].get("price", {})
            # WB values are in kopecks. `product` is the current wallet price;
            # `basic` is the undiscounted catalog price.
            price = (p.get("product") or p.get("total") or p.get("basic") or 0) // 100
        brand = product.get("brand", "")
        if isinstance(brand, list):
            brand = " ".join(map(str, brand))
        result.append({"source": "wb", "url": f"https://www.wildberries.ru/catalog/{card_id}/detail.aspx",
                       "title": product.get("name", ""), "description": str(brand),
                       "price": price or None, "wb_basic_price": (p.get("basic") // 100 if sizes and p.get("basic") else None)})
    return result
