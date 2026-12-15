"""Existing unit tests for billing.py (some fail due to bugs)."""

import pytest

from billing import (
    calculate_average_order_value,
    calculate_discounted_total,
    format_billing_summary,
)


def test_calculate_discounted_total_standard():
    # 20% off $100 should be $80.00
    assert calculate_discounted_total(100.0, 20.0) == 80.0


def test_calculate_discounted_total_zero():
    # 0% off $50 should be $50.00
    assert calculate_discounted_total(50.0, 0.0) == 50.0


def test_calculate_average_order_value_non_empty():
    assert calculate_average_order_value([10.0, 20.0, 30.0]) == 20.0


def test_calculate_average_order_value_empty():
    # Should gracefully return 0.0 instead of raising ZeroDivisionError
    assert calculate_average_order_value([]) == 0.0


def test_format_billing_summary_free_shipping():
    summary = format_billing_summary("  alice smith ", 120.0, 0.1)
    assert summary["customer"] == "Alice Smith"
    assert summary["shipping"] == 0.0
    assert summary["grand_total"] == 132.0


def test_invalid_discount_raises():
    with pytest.raises(ValueError):
        calculate_discounted_total(100.0, 150.0)
