# TRAVO on your phone, and Google Maps

## Which way in

| Where you are | What the phone needs | Command |
| --- | --- | --- |
| Same Wi-Fi or hotspot as the laptop | no internet, no account | `ops/travo phone` |
| Anywhere with mobile data | Tailscale, free for personal use | `ops/travo away` |
| No signal at all | a trip saved beforehand | the Trip tab |

On a hotspot the phone talks to the laptop directly. TRAVO itself still needs internet for weather, search and new places; the local
model, your records, documents and files work without. If the phone's hotspot has no mobile data, they still work.

With no signal and the laptop far away there is no path between the two, whatever the address is. That is what the Trip tab is for: GPS
comes from satellites and needs no internet.

## A Google Maps key (optional: ratings, reviews, opening hours, traffic)

You do these steps yourself, because they involve your Google account and a card.

1. Open https://console.cloud.google.com and make a project, for example `travo`.
2. Billing: add a payment method if it asks for one. Look at the current free monthly amount at https://mapsplatform.google.com/pricing.
3. APIs & Services > Library: enable **Places API (New)** and **Routes API**.
4. APIs & Services > Credentials > Create credentials > API key. Under "API restrictions" allow only those two.
5. Quotas: set a low daily limit for both. Billing > Budgets: set an alert.
6. Put the key in `.env.linux` (on Windows: `.env`), after `TRAVO_GOOGLE_PLACES_KEY=`, and restart TRAVO. Do not paste it into a chat.

TRAVO also counts for itself and stops at `TRAVO_GOOGLE_MONTHLY_LIMIT` requests (900) each month, then uses OpenStreetMap.
