# ADR 040: A phone page over a private network, and a trip pack for no network

Status: accepted, 2026-12-31.

## Decision

- `/phone` is an installable web page. On the same Wi-Fi or hotspot it uses a second, encrypted door on port 8443 (`ops/scripts/phone_door.py`), and the phone needs no internet. The certificate comes from an authority made for this one laptop, whose key is thrown away after signing.
- The raw terminal works only on the laptop itself.
- From elsewhere it reaches the laptop through Tailscale, which gives an encrypted link and a real HTTPS certificate without opening a port. Under any name but localhost a password is required.
- Navigation is left to Google Maps on the phone. TRAVO finds, compares and hands over the destination.
- Places come from OpenStreetMap, or from Google Maps with ratings and traffic if a key is set, up to a monthly limit TRAVO keeps itself.
- Without internet nothing can reach the laptop. So a trip is saved beforehand: hospitals, fuel, hotels, the road. GPS works without internet, and the page does the rest.

## Why

A page needs no app store and works on every phone.

## Limits

A web page cannot open other apps by itself: what the laptop sends needs one tap.
