# WhatsApp order alerts – setup and testing guide

The backend sends WhatsApp alerts through **Meta's WhatsApp Cloud API** (no Twilio,
no monthly fee). Alerts are sent only **after** an order change is saved, on a
background thread, and every attempt is logged in the `outbound_messages` table.

| Workflow step | Event key | Who gets it | Template |
|---|---|---|---|
| Branch submits order | `order_submitted` | Head Office users | `order_new_for_review` |
| HO forwards to Admin | `order_ho_forwarded` | Admin users | `order_for_admin_review` |
| Admin forwards to Factory | `order_admin_forwarded` | Factory users | `order_sent_to_factory` |
| Factory responds *(off by default)* | `order_factory_responded` | HO + Admin | `order_factory_responded` |
| Order completed *(off by default)* | `order_completed_customer` | The ordering branch | `order_completed` |
| Order rejected *(off by default)* | `order_rejected` | Branch + HO/Admin | `order_rejected` |

Turn steps on or off with `MOBILE_ALERT_EVENTS` (comma-separated event keys).
Alerts go to the **mobile number on each user's profile** (Users & Branches page).
10-digit numbers are treated as Indian (+91).

---

## Part A – Test now with Meta's free test number (no business documents needed)

Meta gives every developer app a free test sender number that can message up to
5 verified recipient numbers. Use it to test the whole flow before the real
SIM / business verification are ready. Menu names in Meta's console change from
time to time; the steps below describe what to look for.

### A1. Create the developer app
1. Go to **developers.facebook.com**, log in with your Facebook account, then **My Apps → Create app**.
2. Choose the use case for **WhatsApp / connecting with customers**, type **Business**.
3. When asked for a business portfolio, create a test one (e.g. "SVNLabs Test").
   The real one will be Mahesh's later. Nothing from this test app goes live.
4. In the app, open **WhatsApp → API Setup**. Note down:
   - **Temporary access token** (expires in about 24 hours; generate a new one when needed)
   - **Phone number ID** of the test number (not the phone number itself)
5. Under **To**, add your own number and up to 4 others (e.g. Mahesh and Keerti).
   Each person receives a code on WhatsApp to confirm.
6. Click **Send message** on that page once. You should receive Meta's "Hello World" message.

### A2. Run the backend on your PC (Windows, PowerShell)
```powershell
cd aggrow-web-order\backend
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```
Edit `backend\.env`:
```
DATABASE_URL=sqlite:///./aggrow.db
WHATSAPP_ENABLED=true
WHATSAPP_PROVIDER=meta
META_WA_ACCESS_TOKEN=<temporary token from A1>
META_WA_PHONE_NUMBER_ID=<phone number ID from A1>
META_WA_USE_HELLO_WORLD=true
```
Then:
```powershell
alembic upgrade head
python -m app.db.seed "..\AG - ORDER FORM excel.xlsx"
python -m app.db.bootstrap_admin admin@aggrow.local "ChangeMe123!" "Site Admin"

# Quick check: send Hello World to your own number
python -m app.scripts.send_test_whatsapp 98XXXXXXXX --hello

uvicorn app.main:app --reload --port 8000
```
In a second window:
```powershell
cd aggrow-web-order\frontend
npm install
npm run dev
```
Open http://localhost:5173 and log in as `admin@aggrow.local`. Under **Users & Branches**
create one Customer, one Head Office, one Admin and one Factory user, each with
one of the verified test numbers as their mobile number.

### A3. Run an order through the workflow
Place an order as the Customer, forward it as Head Office, then as Admin. At each
step the right person should receive a WhatsApp. (While `META_WA_USE_HELLO_WORLD=true`
it is always the "Hello World" text. That only proves the plumbing works.)

Check what was sent at http://localhost:8000/docs → **GET /notifications/delivery-log**
(log in as Admin or Head Office), or http://localhost:8000/health.

### A4. Test with our own message templates
In the test app, open **WhatsApp Manager → Message templates → Create template** and
create the templates in **Part C** (category **Utility**, language **English**).
Once they show **Active / Approved**, set `META_WA_USE_HELLO_WORLD=false`, restart
uvicorn, and repeat A3. You can also test one template directly:
```powershell
python -m app.scripts.send_test_whatsapp 98XXXXXXXX --event order_submitted
```

---

## Part B – Go live with Mahesh's business account

1. **Business portfolio** at business.facebook.com (created by Mahesh/Keerti; add
   Sriram as admin). Start **business verification** with the GST certificate etc.
2. **Connect the app** (or create a new one under the real portfolio), add the
   **new SIM number** as the WhatsApp sender, verify it by OTP, and submit the
   **display name** (e.g. "AG Grow Orders").
3. **Payment:** Billing & payments → WhatsApp account → **add funds by UPI**
   (prepaid). Do *not* add a card first; the first method decides prepaid vs invoiced billing.
4. **Templates:** create the Part C templates again in the real WhatsApp account.
5. **Permanent token:** Business settings → **System users** → add an admin system
   user → assign the app and the WhatsApp account (full control) → **Generate token**
   with permissions `whatsapp_business_messaging` and `whatsapp_business_management`,
   expiry **Never**. Store it only in Render's environment settings.
6. **Render (backend service) → Environment:**
   ```
   WHATSAPP_ENABLED=true
   WHATSAPP_PROVIDER=meta
   META_WA_ACCESS_TOKEN=<permanent system user token>
   META_WA_PHONE_NUMBER_ID=<real number's phone number ID>
   META_WA_USE_HELLO_WORLD=false
   META_WA_WEBHOOK_VERIFY_TOKEN=<any long random string>
   META_WA_APP_SECRET=<App settings → Basic → App secret>
   MOBILE_ALERT_EVENTS=order_submitted,order_ho_forwarded,order_admin_forwarded
   ```
7. **Database migration:** this change adds the `outbound_messages` table. Run
   `alembic upgrade head` once against the production database, e.g. from Render's
   Shell, or by using `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   as the start command. If the migration hasn't run, alerts **still send**; only
   the log rows fail (an error appears in the logs).
8. **Webhook (delivery status):** app → WhatsApp → Configuration → Webhook:
   Callback URL `https://<backend-host>/webhooks/whatsapp`, Verify token = the value
   above, then subscribe to the **messages** field.
9. Check `https://<backend-host>/health`, then run one test order end to end
   with Mahesh and Keerti before telling all staff.

---

## Part C – Template texts to submit

Category **Utility**, language **English (en)**. Optional footer: `Automated order alert`.
The **order of the {{n}} placeholders must stay as shown**, because the code fills
them in this order. If you rename a template, change `TEMPLATES` in
`backend/app/services/mobile_alerts.py` as well.

**1. `order_new_for_review`**
```
New order received on the order portal.

Order no: {{1}}
From: {{2}}
Details: {{3}}

Please log in to yourcropcare.in to review and forward it.
```
Samples: `125` · `Madurai Branch` · `AG Grow · 12 products · 40 units`

**2. `order_for_admin_review`**
```
An order is waiting for your review on the order portal.

Order no: {{1}}
From: {{2}}
Forwarded by: {{3}} (Head Office)
Details: {{4}}

Please log in to yourcropcare.in to review and send it to the factory.
```
Samples: `125` · `Madurai Branch` · `Megala` · `AG Grow · 12 products · 40 units`

**3. `order_sent_to_factory`**
```
An order has been approved and sent to the factory.

Order no: {{1}}
From: {{2}}
Approved by: {{3}} (Admin)
Details: {{4}}

Please log in to yourcropcare.in and update item availability.
```
Samples: `125` · `Madurai Branch` · `Keertii` · `AG Grow · 12 products · 40 units`

**4. `order_factory_responded`** *(only if this alert is turned on)*
```
The factory has responded to an order on the order portal.

Order no: {{1}}
From: {{2}}
Details: {{3}}

Please log in to yourcropcare.in to review the availability.
```

**5. `order_completed`** *(only if turned on)*
```
Your order on the order portal has been completed.

Order no: {{1}}
Details: {{2}}

Please log in to yourcropcare.in to view the details.
```

**6. `order_rejected`** *(only if turned on)*
```
An order on the order portal was not approved.

Order no: {{1}}
From: {{2}}
Details: {{3}}
Rejected by: {{4}}

Please log in to yourcropcare.in to see the reason.
```

Keep the wording factual (no offers or promotions). Otherwise Meta may class a
template as *Marketing*, which costs about 7× more.

---

## Troubleshooting (error codes in the delivery log)

| Code | Meaning | Fix |
|---|---|---|
| `no_number` | User has no valid mobile number | Add it on the Users & Branches page |
| `not_configured` | Token / phone number ID missing | Check the environment settings |
| `190` | Access token expired or invalid | Temporary tokens last ~24h; use the permanent System User token |
| `131030` | Recipient not in allowed list | Test number only: add the number under API Setup → To |
| `132001` | Template doesn't exist (or language differs) | Check the name, approval status and that language is `en` |
| `132000` | Number of parameters doesn't match | The template must have exactly the {{n}} placeholders shown in Part C |
| `131026` | Message undeliverable | Number not on WhatsApp, or the user hasn't accepted WhatsApp's latest terms |
| `131042` | Payment issue | Top up the prepaid balance (UPI) |

Email alerts (`MAIL_ENABLED=true` + SMTP settings) and the in-app bell keep working
independently, so they act as a backup if WhatsApp has a problem.
