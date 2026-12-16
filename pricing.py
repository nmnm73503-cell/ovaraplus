"""Subscription prices. TZS is the headline currency; USD is used for card checkout."""
from __future__ import annotations

from country_data import ISO_COUNTRY_NAMES

SUBSCRIPTION_PLANS = {
    "weekly": {"label": "Weekly", "amount": 3000, "checkout_amount": 2564.10, "usd_amount": 2.00, "currency": "TZS", "days": 7, "seats": 4},
    "monthly": {"label": "Monthly", "amount": 10000, "checkout_amount": 8547.01, "usd_amount": 4.00, "currency": "TZS", "months": 1, "seats": 4},
    "semiannual": {"label": "Six months", "amount": 30000, "checkout_amount": 25641.02, "usd_amount": 12.00, "currency": "TZS", "months": 6, "seats": 4},
    "yearly": {"label": "Yearly", "amount": 60000, "checkout_amount": 51282.05, "usd_amount": 24.00, "currency": "TZS", "months": 12, "seats": 4},
}


def _country_code(value):
    text = str(value or "").strip()
    if len(text) == 2 and text.isalpha():
        return text.upper()
    return next(
        (code for code, name in ISO_COUNTRY_NAMES.items() if name.lower() == text.lower()),
        "US",
    )


def format_price(amount, currency):
    return f"{int(amount):,} {currency}".replace(",", " ")


def plan_prices(country):
    code = _country_code(country)
    plans = {
        key: {
            **plan,
            "key": key,
            "display": format_price(plan["amount"], plan["currency"]),
        }
        for key, plan in SUBSCRIPTION_PLANS.items()
    }
    return {
        "country": ISO_COUNTRY_NAMES.get(code, code),
        "country_code": code,
        "currency": "TZS",
        "plans": plans,
    }


def all_country_prices():
    rows = []
    for code, name in sorted(ISO_COUNTRY_NAMES.items(), key=lambda item: item[1]):
        plans = plan_prices(code)["plans"]
        rows.append({
            "country": name,
            "code": code,
            "currency": "TZS",
            "weekly": plans["weekly"]["display"],
            "monthly": plans["monthly"]["display"],
            "semiannual": plans["semiannual"]["display"],
            "yearly": plans["yearly"]["display"],
            "weekly_seats": SUBSCRIPTION_PLANS["weekly"]["seats"],
            "monthly_seats": SUBSCRIPTION_PLANS["monthly"]["seats"],
            "semiannual_seats": SUBSCRIPTION_PLANS["semiannual"]["seats"],
            "yearly_seats": SUBSCRIPTION_PLANS["yearly"]["seats"],
        })
    return rows
