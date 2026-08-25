from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_customer_and_staff_html_are_simulation_and_live():
    customer = (ROOT / "frontend" / "customer" / "index.html").read_text(encoding="utf-8")
    staff = (ROOT / "frontend" / "admin" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "frontend" / "assets" / "app.css").read_text(encoding="utf-8")
    api = (ROOT / "frontend" / "assets" / "api.js").read_text(encoding="utf-8")
    for blob in (customer, staff):
        assert "SIMULATION ONLY" in blob
        assert "app.css" in blob
        assert "api.js" in blob
    assert "--warn" in css
    assert "sessionStorage" in api
    assert "localStorage" not in api
    assert "/api/v1/auth/login" in api or "auth/login" in (ROOT / "frontend" / "assets" / "customer.js").read_text(
        encoding="utf-8"
    )
    customer_js = (ROOT / "frontend" / "assets" / "customer.js").read_text(encoding="utf-8")
    assert "1000000.00" not in customer_js
    assert "/gateway/v1/payments" in customer_js
    staff_js = (ROOT / "frontend" / "assets" / "staff.js").read_text(encoding="utf-8")
    assert "auto-block" in staff_js or "never auto-block" in staff_js or "risk-reviews" in staff_js
    assert "/api/v1/staff/accounts" in staff_js
