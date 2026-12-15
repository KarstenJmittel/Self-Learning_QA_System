"""E-commerce order and billing module (deliberately contains defects for QA demo)."""

import sqlite3

# Security flaw 1: Hardcoded secret API key
STRIPE_API_KEY = "demo_hardcoded_secret_key_for_qa_testing_12345"


def calculate_discounted_total(price: float, discount_percent: float) -> float:
    """Apply a percentage discount to a price.

    BUG: Multiplies by discount_percent instead of subtracting the discount!
    """
    if price < 0 or discount_percent < 0 or discount_percent > 100:
        raise ValueError("Invalid price or discount percentage")
    return round(price * discount_percent, 2)


def calculate_average_order_value(order_totals: list[float]) -> float:
    """Compute the average order value.

    BUG: Does not guard against an empty list (ZeroDivisionError).
    """
    return round(sum(order_totals) / len(order_totals), 2)


def apply_promo_formula(base_amount: float, promo_expression: str) -> float:
    """Evaluate a dynamic promo expression.

    Security flaw 2: Unsafe use of eval() on untrusted input.
    """
    discount = eval(promo_expression)
    return max(0.0, round(base_amount - float(discount), 2))


def fetch_invoice_sql(db_path: str, customer_id: str) -> list[tuple]:
    """Fetch invoices for a customer.

    Security flaw 3: SQL injection via string concatenation.
    """
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    query = "SELECT id, total FROM invoices WHERE customer_id = '" + customer_id + "'"
    cursor.execute(query)
    rows = cursor.fetchall()
    conn.close()
    return rows


def format_billing_summary(customer_name: str, subtotal: float, tax_rate: float) -> dict:
    """Calculate tax, shipping, and grand total for an invoice."""
    tax_amount = round(subtotal * tax_rate, 2)
    shipping_fee = 0.0 if subtotal >= 100.0 else 9.99
    grand_total = round(subtotal + tax_amount + shipping_fee, 2)
    return {
        "customer": customer_name.strip().title(),
        "subtotal": round(subtotal, 2),
        "tax": tax_amount,
        "shipping": shipping_fee,
        "grand_total": grand_total,
    }


def refund_transaction(transaction_id: str, amount: float) -> dict:
    """Process a refund for a completed transaction.

    Defect: Incomplete stub function.
    """
    raise NotImplementedError("Refund logic not implemented yet")
