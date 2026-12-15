"""Reporting utilities (contains intentional duplicate code for QA demo)."""


def generate_monthly_statement(customer_name: str, subtotal: float, tax_rate: float) -> dict:
    """Generate a monthly billing statement (duplicates format_billing_summary)."""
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
