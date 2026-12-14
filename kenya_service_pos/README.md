# Huduma POS - point of sale for Kenyan service businesses

For salons, barbershops, car washes, laundries, repair shops and similar.

## What it covers
- Sales screen with split payment: cash (with change), M-Pesa, card, pay later (deni)
- M-Pesa STK push (Daraja), or type the M-Pesa code by hand
- VAT-inclusive pricing, discounts with a cashier limit, printable and WhatsApp receipts
- Bookings (with staff clash check) and job orders (received, in progress, ready, collected)
- Customers, loyalty points, debts and repayments
- Services, products, stock, weighted average cost, suppliers
- Cash shifts, expenses, profit and loss, staff commission, CSV export
- Roles: admin, manager, cashier, attendant. Audit log.

## Setup
1. Install Python 3.10+ and MySQL 8 (or MariaDB; XAMPP works).
2. In this folder:

       python -m venv venv
       venv\Scripts\activate          (Linux/Mac: source venv/bin/activate)
       pip install -r requirements.txt

3. If your MySQL has a password, type it in `config.py`. XAMPP's default needs no change.
4. Start it:  `python app.py`  then open http://127.0.0.1:5000
   The database and tables are created automatically. The first visit creates the owner account.
5. Optional sample data:  `python seed.py salon`  (or carwash, laundry, repair)

## First day
1. Settings: business name, KRA PIN, till number, VAT.
2. Services & products: add your price list. Stock: enter opening quantities.
3. Staff: add cashiers and attendants with commission rates.
4. Cash shift: open with your float, then sell. Close by counting the drawer.

## M-Pesa prompt
Create an app at https://developer.safaricom.co.ke and put the keys in `config.py`.
`MPESA_CALLBACK_BASE` must be a public HTTPS address that reaches this system;
Safaricom cannot call 127.0.0.1. Test in sandbox before going live.
A push only shows on the sales screen once the key, secret, passkey, callback_base and token are filled in.

## Limits to know
- **KRA eTIMS is not integrated.** Receipts are not eTIMS tax invoices.
- Card payments are recorded only; there is no card terminal link.
- A typed M-Pesa code is checked for format and reuse, not verified with Safaricom.
  Confirm the SMS on the till phone.
- For online hosting use HTTPS and a production server (for example `waitress-serve app:app`),
  and set SESSION_COOKIE_SECURE in `app.py`.
- Back up the database daily with `mysqldump kenya_pos > backup.sql`.
