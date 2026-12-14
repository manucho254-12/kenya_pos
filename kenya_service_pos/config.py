"""All settings are here. Edit the values below and restart app.py."""
import secrets
from pathlib import Path

# ---- MySQL (these defaults match a fresh XAMPP install) ----
DB = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "",  # type your MySQL password here if you have one
}
DB_NAME = "kenya_pos"

# ---- M-Pesa Daraja (optional; cashiers can also type the code by hand) ----
MPESA = {
    "env": "sandbox",  # "production" when going live
    "key": "",
    "secret": "",
    "shortcode": "174379",
    "passkey": "",
    "type": "CustomerPayBillOnline",  # "CustomerBuyGoodsOnline" for a Till
    "till": "",  # Till number for Buy Goods, empty for Paybill
    "callback_base": "",  # public https address of this system
    "token": "",  # any long random text
}


def load_secret_key():
    """Create a random login key on first run and reuse it afterwards."""
    path = Path(__file__).with_name("secret.key")
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


SECRET_KEY = load_secret_key()
