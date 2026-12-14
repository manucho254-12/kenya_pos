"""Safaricom Daraja STK push (Lipa na M-Pesa Online)."""
import base64

import requests

import config
from helpers import UserError, now


def base_url():
    host = "api" if config.MPESA["env"] == "production" else "sandbox"
    return f"https://{host}.safaricom.co.ke"


def is_configured():
    m = config.MPESA
    return all((m["key"], m["secret"], m["passkey"], m["callback_base"], m["token"]))


def access_token():
    response = requests.get(
        base_url() + "/oauth/v1/generate?grant_type=client_credentials",
        auth=(config.MPESA["key"], config.MPESA["secret"]), timeout=20)
    response.raise_for_status()
    return response.json()["access_token"]


def stk_push(phone, amount, reference):
    """Prompt the customer's phone for a PIN. Returns the CheckoutRequestID."""
    if not is_configured():
        raise UserError("M-Pesa prompt is not set up. Type the M-Pesa code instead.")
    if amount != int(amount) or amount < 1:
        raise UserError("M-Pesa prompts need a whole shilling amount.")
    m = config.MPESA
    stamp = now().strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(f"{m['shortcode']}{m['passkey']}{stamp}".encode()).decode()
    payload = {
        "BusinessShortCode": m["shortcode"],
        "Password": password,
        "Timestamp": stamp,
        "TransactionType": m["type"],
        "Amount": int(amount),
        "PartyA": phone,
        "PartyB": m["till"] or m["shortcode"],
        "PhoneNumber": phone,
        "CallBackURL": f"{m['callback_base']}/mpesa/callback/{m['token']}",
        "AccountReference": reference[:12],
        "TransactionDesc": "POS payment",
    }
    try:
        response = requests.post(
            base_url() + "/mpesa/stkpush/v1/processrequest", json=payload,
            headers={"Authorization": f"Bearer {access_token()}"}, timeout=30)
        data = response.json()
    except (requests.RequestException, ValueError, KeyError):
        raise UserError("Could not reach M-Pesa. Try again or type the code.")
    if data.get("ResponseCode") != "0":
        raise UserError(data.get("errorMessage") or "M-Pesa rejected the request.")
    return data["CheckoutRequestID"]
