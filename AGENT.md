# Listing agent (runs every 2 hours as a Claude scheduled task)

Goal: keep `listings.json` fresh for Marina's family. Public pages only. Never log in anywhere, never scrape Facebook, never invent a listing.

Search: rentals (flats and houses) in Madrid (Vallecas and surroundings), Valencia and Gandia; EUR 900-1400/month; 2+ bedrooms; garage preferred.

Each run:
1. Read `listings.json`.
2. Use web search (standard mode, 6-10 searches, e.g. "alquiler piso garaje Vallecas", "alquiler piso Gandia garaje") to find currently advertised listings. Only add a listing if you opened its real URL and saw price, bedrooms and place.
3. For each new listing append an object with the same fields as existing entries (price, bedrooms, m2, features, title, source, url, description, desc_es, score, good, warnings, id, first_seen, last_seen, status:"active", zone, region, baths, seller_type, furnished, direct, type, subtype, ring). Leave lat/lng and x/y out if unknown.
4. For listings seen again, set `last_seen` to now. If a listing is not seen for 14 days, set status "gone" (keep older listings visible as past ones; never delete them).
5. Set `updated` to the current UTC time, `robot_live` to true, and append one line to `log` ({t, es, en}) saying honestly how many were added/checked.
6. Commit only `listings.json` to `main` and push. If nothing could be verified, still update `updated` and log it.
