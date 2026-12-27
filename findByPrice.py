"""Search Wizz Air's direct routes for fares near a target price."""

import argparse
import json
import math
import time
from datetime import datetime, timedelta
from pathlib import Path

TARGET_EUR = 65.99
MAX_UNDER_EUR = 1.0  # Allow fares below the target.
MAX_OVER_EUR = 5.0  # Set to 0 for an exact-price-only search.

DAYS_AHEAD = (90, 450)  # Search from 90 days ahead to 365 days ahead
MAX_WINDOW_DAYS = 30  # Timetable endpoint limit
REQUEST_DELAY_SECONDS = 1.5
RETRY_ATTEMPTS = 1  # Do not multiply load while the API is returning 503.
MAX_CONSECUTIVE_503 = 10
NEARBY_AIRPORTS_KM = 150
STOP_ON_EXACT_MATCH = True  # Stop searching after the first exact match is found.

PRIORITY_ROUTES = [
    # Add routes in the order they should be searched, for example:
    ("EIN", "WAW"),
]


def date_windows(start, end, max_days=MAX_WINDOW_DAYS):
    current = start
    while current <= end:
        window_end = min(current + timedelta(days=max_days - 1), end)
        yield current, window_end
        current = window_end + timedelta(days=1)


def timetable_with_retry(client, search, label):
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            return client.get_timetable(search)
        except Exception as error:
            if "503" not in str(error) or attempt == RETRY_ATTEMPTS:
                raise
            delay = 2 ** attempt
            print(
                f"retry {label} after 503 "
                f"(attempt {attempt + 1}/{RETRY_ATTEMPTS}) in {delay}s"
            )
            time.sleep(delay)


def fare_in_eur(price):
    if price.currency == "EUR":
        return price.amount
    if price.exchanged_currency == "EUR" and price.exchanged_amount is not None:
        return price.exchanged_amount
    return None


def haversine_km(a, b):
    lat1, lon1 = math.radians(a["lat"]), math.radians(a["lon"])
    lat2, lon2 = math.radians(b["lat"]), math.radians(b["lon"])
    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1
    h = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    )
    return 6371 * 2 * math.asin(math.sqrt(h))


def nearby_airports(airport_data, iata, radius_km=NEARBY_AIRPORTS_KM):
    """Return IATA codes for airports near iata, ordered by distance."""
    if iata not in airport_data:
        return [iata]

    origin = airport_data[iata]
    nearby = []
    for code, airport in airport_data.items():
        if airport.get("lat") is None or airport.get("lon") is None:
            continue
        distance = haversine_km(origin, airport)
        if distance <= radius_km:
            nearby.append((distance, code))
    return [code for _, code in sorted(nearby, key=lambda item: (item[0], item[1]))]


def expanded_priority_routes(priority_entries, airport_data=None):
    """
    Expand ('EIN', 'WAW') to nearby EIN and WAW routes.
    ('EIN', 'WAW', 'WRO') also expands every nearby origin/destination pair.
    """
    routes = []
    seen = set()
    for entry in priority_entries:
        if len(entry) < 2:
            continue

        origins = [entry[0]]
        destinations = list(entry[1:])

        if airport_data is not None:
            origins = nearby_airports(airport_data, entry[0])
            destinations = list(dict.fromkeys(
                nearby
                for destination in entry[1:]
                for nearby in nearby_airports(airport_data, destination)
            ))

        for origin in origins:
            for destination in destinations:
                route = (origin, destination)
                if route not in seen:
                    seen.add(route)
                    routes.append(route)
    return routes


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-eur", type=float, default=TARGET_EUR)
    parser.add_argument("--max-under-eur", type=float, default=MAX_UNDER_EUR)
    parser.add_argument("--max-over-eur", type=float, default=MAX_OVER_EUR)
    parser.add_argument(
        "--days-ahead", type=int, nargs=2, metavar=("FROM", "TO"),
        default=DAYS_AHEAD,
    )
    parser.add_argument(
        "--routes",
        help="Comma-separated direct route pairs, such as EIN-WAW,EIN-WRO. "
        "Omit to scan the entire Wizz Air network.",
    )
    parser.add_argument(
        "--json-output", type=Path,
        help="Optionally write matching fares and search metadata to JSON.",
    )
    parser.add_argument(
        "--continue-after-exact", action="store_true",
        help="Continue checking all selected routes after an exact-price match.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    target_eur = args.target_eur
    max_under_eur = args.max_under_eur
    max_over_eur = args.max_over_eur
    days_ahead = tuple(args.days_ahead)
    if days_ahead[0] < 0 or days_ahead[1] < days_ahead[0]:
        raise SystemExit("--days-ahead must be non-negative and end >= start")
    if max_under_eur < 0 or max_over_eur < 0:
        raise SystemExit("Price tolerances must be non-negative")

    try:
        import airportsdata
        from flywizz import TimetableSearch, WizzAir
    except ImportError as error:
        raise SystemExit(
            "Missing search dependency. Install with: "
            "python -m pip install flywizz airportsdata"
        ) from error

    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    start = today + timedelta(days=days_ahead[0])
    end = today + timedelta(days=days_ahead[1])
    windows = list(date_windows(start, end))
    windows.reverse()  # Search the farthest dates first.

    airport_data = airportsdata.load("IATA")
    if args.routes:
        priority_routes = []
        for route_text in args.routes.split(","):
            parts = route_text.strip().upper().split("-")
            if len(parts) != 2 or not all(parts):
                raise SystemExit(
                    f"Invalid route {route_text!r}; expected ORIGIN-DESTINATION"
                )
            priority_routes.append((parts[0], parts[1]))
    else:
        priority_routes = expanded_priority_routes(PRIORITY_ROUTES, airport_data)

    client = WizzAir()
    try:
        network = client.get_network()
        stations = {station.iata: station for station in network.stations}
        routes = []
        for origin in network.stations:
            for connection in origin.connections:
                if not connection.is_direct or connection.iata not in stations:
                    continue
                routes.append((
                    origin.iata,
                    connection.iata,
                    connection.operation_start_date,
                    origin.name,
                    stations[connection.iata].name,
                ))

        if args.routes:
            requested_routes = set(priority_routes)
            routes = [
                route for route in routes
                if (route[0], route[1]) in requested_routes
            ]

        priority_indexes = {
            route: index for index, route in enumerate(priority_routes)
        }
        routes.sort(
            key=lambda route: priority_indexes.get(
                (route[0], route[1]), len(priority_routes)
            )
        )

        print(
            f"Found {len(routes)} direct Wizz routes. Searching "
            f"{start.date()} through {end.date()}, fares from €{target_eur - max_under_eur:.2f} "
            f"to €{target_eur + max_over_eur:.2f}; exact €{target_eur:.2f} matches are highlighted; "
            f"checking {len(priority_routes)} configured priority routes first."
        )

        unsupported_routes = set()
        found_count = 0
        consecutive_503 = 0
        api_unavailable = False
        stop_search = False
        matches = []
        for index, (origin, destination, operation_start, origin_name, destination_name) in enumerate(routes, 1):
            if index % 100 == 1 or (origin, destination) in priority_indexes:
                print(f"Checking route {index}/{len(routes)}: {origin} → {destination}")

            for window_start, window_end in windows:
                route = (origin, destination)
                if route in unsupported_routes:
                    continue
                if operation_start is not None and operation_start > window_end:
                    continue

                label = (
                    f"{origin}-{destination} "
                    f"{window_start.date()}..{window_end.date()}"
                )
                try:
                    search = TimetableSearch(
                        origin=origin,
                        destination=destination,
                        date_from=window_start,
                        date_to=window_end,
                    )
                    entries = timetable_with_retry(client, search, label)
                    consecutive_503 = 0
                    route_matches = []
                    for entry in entries:
                        if entry.price is None:
                            continue
                        price_eur = fare_in_eur(entry.price)
                        if price_eur is None or not target_eur - max_under_eur <= price_eur <= target_eur + max_over_eur:
                            continue
                        route_matches.append((entry.departure_date, price_eur))

                    for departure, price_eur in sorted(route_matches, key=lambda match: match[0]):
                        exact_marker = "★ EXACT MATCH" if price_eur == target_eur else ""
                        print(
                            f"MATCH: {departure.date()}  €{price_eur:.2f}  "
                            f"{exact_marker}  {origin_name} ({origin}) → "
                            f"{destination_name} ({destination})"
                        )
                        matches.append({
                            "departure_date": departure.date().isoformat(),
                            "price_eur": price_eur,
                            "origin_code": origin,
                            "origin_name": origin_name,
                            "destination_code": destination,
                            "destination_name": destination_name,
                        })
                        found_count += 1
                        if (
                            STOP_ON_EXACT_MATCH
                            and not args.continue_after_exact
                            and price_eur == target_eur
                        ):
                            stop_search = True
                            break
                except Exception as error:
                    if "InvalidMarket" in str(error):
                        unsupported_routes.add(route)
                    elif "503" in str(error):
                        consecutive_503 += 1
                        if consecutive_503 == 1:
                            print(f"Timetable API returned 503 for {label}.")
                        if consecutive_503 >= MAX_CONSECUTIVE_503:
                            api_unavailable = True
                            print(
                                "Stopping scan to avoid further requests: "
                                f"{MAX_CONSECUTIVE_503} consecutive timetable requests returned 503."
                            )
                    else:
                        print(f"skip {label}: {error}")
                finally:
                    if not api_unavailable and not stop_search:
                        time.sleep(REQUEST_DELAY_SECONDS)

                if stop_search:
                    break

                if api_unavailable:
                    break
            if stop_search or api_unavailable:
                break

        if stop_search:
            print("Stopped after the first exact match.")
        if found_count == 0:
            if not api_unavailable:
                print("No matching fare found in the searched date range.")
        else:
            print(f"Found {found_count} matching fares.")
        if args.json_output:
            payload = {
                "generated_at": datetime.now().astimezone().isoformat(),
                "target_eur": target_eur,
                "max_under_eur": max_under_eur,
                "max_over_eur": max_over_eur,
                "date_from": start.date().isoformat(),
                "date_to": end.date().isoformat(),
                "routes_searched": len(routes),
                "api_unavailable": api_unavailable,
                "stopped_on_exact_match": stop_search,
                "matches": matches,
            }
            args.json_output.parent.mkdir(parents=True, exist_ok=True)
            args.json_output.write_text(
                json.dumps(payload, indent=2), encoding="utf-8"
            )
            print(f"Wrote results to {args.json_output}")
        print("Search complete.")
    finally:
        client.close()


if __name__ == "__main__":
    main()