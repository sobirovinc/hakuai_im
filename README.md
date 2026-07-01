# Clinic Inventory Management

Django inventory management for clinics with medicine search, barcode scanner workflow, stock audit trail, role-based access, and Telegram alerts.

## Setup

```powershell
env\Scripts\python.exe -m pip install -r requirements.txt
env\Scripts\python.exe manage.py migrate
env\Scripts\python.exe manage.py createsuperuser
env\Scripts\python.exe manage.py runserver
```

Open `http://127.0.0.1:8000/` and sign in.

## Roles

Superusers and users with the Admin role can manage medicines, users, reports, and Telegram settings.
Staff users can search inventory, add stock, remove stock, and view history.

## Barcode workflow

The dashboard and medicine list search fields autofocus. A keyboard-style barcode scanner can scan directly into the search field and submit with Enter. Exact barcode matches open the medicine page immediately, where the operator enters quantity and presses Save Transaction.

## Telegram notifications

Configure Telegram from `Telegram` in the navigation:

- Bot token
- Chat ID
- Enable notifications
- Low stock, out of stock, and daily summary switches

Stock alerts are sent automatically after stock transactions. To schedule the daily summary, run this command once per day with Windows Task Scheduler:

```powershell
cd C:\Users\Alisher\hakuai_im
env\Scripts\python.exe manage.py send_daily_summary
```

## Search

Medicine search checks name, generic name, barcode, aliases, Kanji, Katakana, Hiragana, and Romaji forms. `pykakasi` generates Hiragana and Romaji fields automatically when medicines and aliases are saved.

## Data integrity

Stock cannot become negative. All stock changes must go through stock transactions, which store the medicine, user, action, quantity, stock before, stock after, timestamp, and note.
