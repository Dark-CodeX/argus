"""
Fetch and store the latest market data for every asset in the `assets` table.

Run from the `backend/` folder whenever you want fresh prices:

    python update_market_data.py

For each asset it resumes from the last stored date (re-fetching that day so a
partial bar from earlier in the session gets overwritten), then upserts.
Assets with no data yet are loaded from 2013-01-01.
"""

import time
from datetime import date, timedelta

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models.asset import Asset
from app.models.market_prices import MarketPrice
from app.services.market_data import ingest_historical_data


FALLBACK_START_DATE = date(2013, 1, 1)
PAUSE_BETWEEN_SYMBOLS_SECONDS = 0.5
MAX_ATTEMPTS = 3


def last_stored_date(db, asset_id) -> date | None:
    return db.scalar(
        select(func.max(MarketPrice.price_date)).where(
            MarketPrice.asset_id == asset_id
        )
    )


def main() -> None:
    db = SessionLocal()

    # Yahoo's `end` is exclusive, so +1 day to include today's bar.
    end_date = date.today() + timedelta(days=1)

    updated = 0
    up_to_date = 0
    failed: dict[str, str] = {}

    try:
        assets = db.scalars(select(Asset).order_by(Asset.symbol)).all()

        if not assets:
            raise SystemExit("No assets found. Run seed_nifty.py first.")

        print(f"Updating {len(assets)} assets up to {date.today()}\n")

        for index, asset in enumerate(assets, start=1):
            before = last_stored_date(db, asset.id)
            start_date = before or FALLBACK_START_DATE

            count = None
            last_error = ""

            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    count = ingest_historical_data(
                        asset_id=asset.id,
                        start_date=start_date,
                        end_date=end_date,
                        db=db,
                    )
                    break
                except Exception as exc:  # noqa: BLE001 - report and continue
                    db.rollback()
                    last_error = f"{type(exc).__name__}: {exc}"

                    if attempt < MAX_ATTEMPTS:
                        time.sleep(2 * attempt)

            label = f"[{index}/{len(assets)}] {asset.symbol:15s}"

            if count is None:
                failed[asset.symbol] = last_error
                print(f"{label} FAILED ({last_error})")
            elif count == 0:
                up_to_date += 1
                print(f"{label} no new data (last: {before})")
            else:
                after = last_stored_date(db, asset.id)

                if after == before:
                    up_to_date += 1
                    print(f"{label} refreshed {after}")
                else:
                    updated += 1
                    print(f"{label} {before} -> {after}")

            time.sleep(PAUSE_BETWEEN_SYMBOLS_SECONDS)

        print("\n" + "=" * 60)
        print(f"Advanced to a newer date: {updated}")
        print(f"Already current:          {up_to_date}")

        if failed:
            print(f"Failed:                   {len(failed)}")
            for symbol, reason in failed.items():
                print(f"  - {symbol}: {reason}")
    finally:
        db.close()


if __name__ == "__main__":
    main()