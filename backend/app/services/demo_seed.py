"""Seed realistic, deterministic B2B demo accounts and datasets for the current user."""

from __future__ import annotations

import csv
import io
import random
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Account, Dataset
from app.services.dataset_storage import persist_cleaned_dataset

DEMO_ACCOUNTS = [
    ("Northstar Cloud Systems", "Cloud Infrastructure", "northstarcloud.io", 420, Decimal("68500000.00"), "United States"),
    ("Veloce FinTech", "Financial Services", "velocefintech.com", 210, Decimal("31200000.00"), "United Kingdom"),
    ("Helios BioLabs", "Healthcare", "heliosbiolabs.org", 680, Decimal("112000000.00"), "Germany"),
    ("Kestrel Robotics", "Manufacturing", "kestrelrobotics.ai", 145, Decimal("19400000.00"), "United States"),
    ("Aurelia Retail Group", "E-Commerce", "aureliaretail.co", 920, Decimal("145000000.00"), "Canada"),
    ("Cobalt Security Labs", "Cybersecurity", "cobaltsec.dev", 95, Decimal("12800000.00"), "United States"),
    ("Solstice Energy Grid", "Energy", "solsticegrid.com", 510, Decimal("84000000.00"), "Australia"),
    ("Meridian Logistics", "Supply Chain", "meridianlogistics.net", 330, Decimal("47600000.00"), "Singapore"),
]

_INDUSTRIES = [
    "Cloud Infrastructure",
    "Cybersecurity",
    "Financial Services",
    "Healthcare",
    "E-Commerce",
    "Manufacturing",
    "Developer Tools",
]
_REGIONS = ["United States", "United Kingdom", "Germany", "Canada", "Australia", "Singapore"]


def _generate_demo_csv(*, rows: int, labeled: bool, seed: int) -> bytes:
    rng = random.Random(seed)
    buf = io.StringIO()
    headers = [
        "company_name",
        "industry",
        "website",
        "employee_count",
        "annual_revenue",
        "country_region",
        "website_visits_30d",
        "pricing_page_views",
        "demo_requested",
        "email_engagement_score",
    ]
    if labeled:
        headers.append("converted")

    writer = csv.writer(buf)
    writer.writerow(headers)

    prefixes = ["Apex", "Nova", "Vertex", "Pulse", "Stratos", "Beacon", "Quanta", "Signal", "Lumen", "Vector", "Harbor", "Forge"]
    suffixes = ["Labs", "Systems", "Cloud", "Data", "Dynamics", "Tech", "Works", "Analytics", "Platforms", "Corp"]

    for i in range(1, rows + 1):
        company = f"{prefixes[i % len(prefixes)]} {suffixes[(i * 3) % len(suffixes)]} {i}"
        industry = rng.choice(_INDUSTRIES)
        website = f"{company.lower().replace(' ', '')}.example.com"
        employees = rng.randint(25, 2500)
        revenue = round(employees * rng.uniform(95_000, 240_000), 2)
        region = rng.choice(_REGIONS)

        # Latent intent propensity for realistic signal correlation
        high_fit = (1 if industry in {"Cloud Infrastructure", "Cybersecurity", "Developer Tools"} else 0) + (1 if employees >= 200 else 0)
        visits = rng.randint(12, 65) if high_fit >= 1 and rng.random() < 0.65 else rng.randint(0, 18)
        pricing_views = rng.randint(2, 12) if visits >= 15 and rng.random() < 0.7 else rng.randint(0, 3)
        demo_req = 1 if (pricing_views >= 3 and rng.random() < 0.65) or rng.random() < 0.1 else 0
        email_score = round(min(100.0, max(5.0, 22 + visits * 0.7 + pricing_views * 3.1 + demo_req * 18 + rng.gauss(0, 10))), 1)

        row: list[Any] = [
            company,
            industry,
            website,
            employees,
            f"{revenue:.2f}",
            region,
            visits,
            pricing_views,
            demo_req,
            email_score,
        ]
        if labeled:
            logit = -3.4 + 0.045 * visits + 0.28 * pricing_views + 1.65 * demo_req + 0.025 * email_score + 0.35 * high_fit + rng.gauss(0, 0.5)
            prob = 1.0 / (1.0 + (2.718281828 ** (-logit)))
            converted = 1 if rng.random() < prob else 0
            row.append(converted)

        writer.writerow(row)

    return buf.getvalue().encode("utf-8")


def seed_demo_workspace(db: Session, owner_user_id: int) -> dict[str, Any]:
    existing_websites = set(
        db.scalars(select(Account.website).where(Account.owner_user_id == owner_user_id)).all()
    )
    accounts_created = 0
    for company_name, industry, website, emp, rev, region in DEMO_ACCOUNTS:
        if website in existing_websites:
            continue
        db.add(Account(
            owner_user_id=owner_user_id,
            company_name=company_name,
            industry=industry,
            website=website,
            employee_count=emp,
            annual_revenue=rev,
            country_region=region,
        ))
        accounts_created += 1
    if accounts_created:
        db.commit()

    existing_datasets = set(
        db.scalars(select(Dataset.original_filename).where(Dataset.owner_user_id == owner_user_id)).all()
    )
    datasets_created: list[str] = []

    if "b2b_intent_signals_demo.csv" not in existing_datasets:
        csv_bytes = _generate_demo_csv(rows=120, labeled=True, seed=42)
        persist_cleaned_dataset(db, csv_bytes, "b2b_intent_signals_demo.csv", owner_user_id)
        datasets_created.append("b2b_intent_signals_demo.csv")

    if "q4_target_accounts_demo.csv" not in existing_datasets:
        csv_bytes = _generate_demo_csv(rows=25, labeled=False, seed=99)
        persist_cleaned_dataset(db, csv_bytes, "q4_target_accounts_demo.csv", owner_user_id)
        datasets_created.append("q4_target_accounts_demo.csv")

    return {
        "accounts_created": accounts_created,
        "datasets_created": datasets_created,
        "message": (
            f"Added {accounts_created} demo accounts and {len(datasets_created)} demo datasets."
            if (accounts_created or datasets_created)
            else "Demo accounts and datasets are already loaded in this workspace."
        ),
    }
