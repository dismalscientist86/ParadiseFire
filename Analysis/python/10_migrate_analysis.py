"""
10_migrate_analysis.py
Where did Paradise residents go? Block-group-level migration flows from
MIGRATE (IPUMS NHGIS), cross-checked against IRS SOI county flows.

Input:  Analysis/data/migration/migrate_YYYY.zip (national file, from
        https://www.nhgis.org/migrate). Every year found there is processed, so
        additional years can be added by dropping in the zip.
        File year t covers moves between t-1 and t: migrate_2019 is the fire year.

Geography: MIGRATE uses 2010 block groups. The four Paradise tracts cover the
same land in 2010 and 2020 geography, so PARADISE_TRACTS applies unchanged.

Terms of use: MIGRATE may not be redistributed, and results must not risk
identifying individuals. Block-group extracts therefore stay in DATA_DIR; only
aggregates with at least MIN_FLOW people are written to the repository.

Cite both:
  Agostini et al. (2026), Nature Communications 17, 1265.
    doi.org/10.1038/s41467-025-68019-2
  Agostini et al. (2026), MIGRATE Version 1.0 [dataset]. IPUMS NHGIS.
    doi.org/10.18128/D052.V1
"""
import argparse
import re
import zipfile

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests

from config import (
    ANALYSIS_DIR,
    BUTTE_COUNTY_FIPS,
    DATA_DIR,
    GRAPHS_MIGRATION,
    PARADISE_TRACTS,
    TABLES_DIR,
)

MIGRATE_RAW_DIR = ANALYSIS_DIR / "data" / "migration"
MIGRATE_DIR = DATA_DIR / "migration" / "migrate"
SOI_DIR = DATA_DIR / "migration" / "soi"
COUNTY_NAMES_URL = (
    "https://www2.census.gov/geo/docs/reference/codes2020/national_county2020.txt"
)

MIN_FLOW = 10  # smallest flow (people) written to the repository

# Butte County zones, 2010 tracts (last six digits)
RIDGE_TRACTS = ["001702", "001703", "001704", "002200", "002300"]
CHICO_TRACTS_2010 = [
    "000102", "000103", "000104", "000201", "000202", "000300", "000401",
    "000402", "000501", "000502", "000601", "000603", "000604", "000700",
    "000800", "000901", "000903", "000904", "001000", "001100", "001200",
    "001300", "001400",
]
OROVILLE_TRACTS = [
    "002500", "002601", "002602", "002700", "002800", "002900", "003001",
    "003002", "003100", "003200", "003700",
]

PARADISE = "Paradise"
RIDGE = "Magalia & nearby ridge"
CHICO = "Chico"
OROVILLE = "Oroville area"
OTHER_BUTTE = "Other Butte"
REST_CA = "Rest of California"
BUTTE_ZONES = [PARADISE, RIDGE, CHICO, OROVILLE, OTHER_BUTTE]

INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e1e0d9"
BLUE, ORANGE = "#257de0", "#f47230"
NEUTRAL = "#c3c2b7"


def butte_zone(tract: pd.Series) -> pd.Series:
    """Map 11-digit Butte County tracts to analysis zones (NaN elsewhere)."""
    lookup = {t: PARADISE for t in PARADISE_TRACTS}
    for codes, name in [
        (RIDGE_TRACTS, RIDGE),
        (CHICO_TRACTS_2010, CHICO),
        (OROVILLE_TRACTS, OROVILLE),
    ]:
        lookup.update({BUTTE_COUNTY_FIPS + c: name for c in codes})
    zone = tract.map(lookup)
    return zone.mask(
        zone.isna() & tract.str.startswith(BUTTE_COUNTY_FIPS), OTHER_BUTTE
    )


# ----------------------------------------------------------------------------
# Extraction
# ----------------------------------------------------------------------------

def extract_year(year: int, force: bool = False):
    """
    One pass over the ~3 GB national file. Returns (and caches):
      flows  - every block-group pair with an origin or destination in Butte
      ca     - California block-group origins: stayers, movers within county,
               movers out of county (for comparison rates)
    """
    flows_path = MIGRATE_DIR / f"migrate_{year}_butte.parquet"
    ca_path = MIGRATE_DIR / f"migrate_{year}_ca_origins.parquet"
    if flows_path.exists() and ca_path.exists() and not force:
        print(f"  {year}: loading cached extract")
        return pd.read_parquet(flows_path), pd.read_parquet(ca_path)

    print(f"  {year}: scanning national file (several minutes)...")
    butte_parts, ca_parts, n_rows = [], [], 0
    with zipfile.ZipFile(MIGRATE_RAW_DIR / f"migrate_{year}.zip") as z:
        with z.open(f"migrate_{year}.csv") as f:
            # Integer GEOIDs are far faster to filter than strings
            reader = pd.read_csv(
                f,
                dtype={"Origin": "int64", "Destination": "int64", "Flow": "float64"},
                chunksize=5_000_000,
            )
            butte = int(BUTTE_COUNTY_FIPS)
            for chunk in reader:
                n_rows += len(chunk)
                o_cty = chunk["Origin"] // 10**7
                d_cty = chunk["Destination"] // 10**7
                butte_parts.append(chunk[(o_cty == butte) | (d_cty == butte)])

                in_ca = o_cty // 1000 == 6
                c = chunk[in_ca]
                kind = np.select(
                    [
                        c["Origin"] == c["Destination"],
                        o_cty[in_ca] == d_cty[in_ca],
                    ],
                    ["stayed", "moved_in_county"],
                    "left_county",
                )
                ca_parts.append(c.groupby(["Origin", kind])["Flow"].sum())

    flows = pd.concat(butte_parts, ignore_index=True)
    flows.columns = ["origin", "dest", "flow"]
    for col in ["origin", "dest"]:
        flows[col] = flows[col].astype(str).str.zfill(12)

    ca = pd.concat(ca_parts).groupby(level=[0, 1]).sum().unstack(fill_value=0)
    ca.index = ca.index.astype(str).str.zfill(12)
    ca = ca.rename_axis("origin").rename_axis(None, axis=1).reset_index()

    MIGRATE_DIR.mkdir(parents=True, exist_ok=True)
    flows.to_parquet(flows_path, index=False)
    ca.to_parquet(ca_path, index=False)
    print(f"    {n_rows:,} rows scanned, {len(flows):,} involve Butte County")
    return flows, ca


def load_county_names() -> pd.Series:
    """5-digit county FIPS -> 'Name, ST'."""
    path = MIGRATE_DIR / "national_county2020.txt"
    if not path.exists():
        r = requests.get(COUNTY_NAMES_URL, timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
    d = pd.read_csv(path, sep="|", dtype=str)
    names = d["COUNTYNAME"].str.replace(" County", "", regex=False) + ", " + d["STATE"]
    return pd.Series(names.values, index=d["STATEFP"] + d["COUNTYFP"])


# ----------------------------------------------------------------------------
# Analysis
# ----------------------------------------------------------------------------

def outcome_rates(ca: pd.DataFrame) -> pd.DataFrame:
    """Share of each origin zone's residents who stayed / moved / left."""
    cols = ["stayed", "moved_in_county", "left_county"]
    d = ca.copy()
    d["zone"] = butte_zone(d["origin"].str[:11]).fillna(REST_CA)
    out = d.groupby("zone")[cols].sum().reindex(BUTTE_ZONES + [REST_CA])
    out.insert(0, "residents", out[cols].sum(axis=1))
    for c in cols:
        out[f"{c}_pct"] = 100 * out[c] / out["residents"]
    return out.reset_index()


def paradise_destinations(flows: pd.DataFrame, names: pd.Series) -> pd.DataFrame:
    """Paradise movers by destination: zones inside Butte, counties elsewhere."""
    d = flows[
        flows["origin"].str[:11].isin(PARADISE_TRACTS)
        & (flows["origin"] != flows["dest"])
    ].copy()
    county = d["dest"].str[:5]
    zone = butte_zone(d["dest"].str[:11])
    d["destination"] = zone.fillna(county.map(names)).fillna(county)
    d["area"] = np.select(
        [county == BUTTE_COUNTY_FIPS, county.str[:2] == "06"],
        ["Butte County", "Rest of California"],
        "Out of state",
    )
    out = d.groupby(["area", "destination"])["flow"].sum().reset_index()
    out["pct_of_movers"] = 100 * out["flow"] / out["flow"].sum()
    return out.sort_values("flow", ascending=False, ignore_index=True)


def irs_comparison(flows: pd.DataFrame, names: pd.Series, year: int):
    """
    Butte County out-migration by destination county, MIGRATE vs IRS
    exemptions (people on returns). IRS counties below its disclosure
    threshold are absent, so only counties it lists are compared. The real
    county-equivalent rows are identified by state FIPS <= 56 and county != 000;
    codes 001 and 003 are genuine counties in those states.
    """
    path = SOI_DIR / f"countyoutflow_{year - 1}_{year}.csv"
    if not path.exists():
        print(f"  {path.name} not found - run 06_migration_analysis.py first")
        return None
    d = pd.read_csv(path, dtype=str, encoding="latin-1")
    d = d[(d["y1_statefips"].astype(int) == 6) & (d["y1_countyfips"].astype(int) == 7)]
    total = pd.to_numeric(
        d.loc[
            (d["y2_statefips"].astype(int) == 97) & (d["y2_countyfips"].astype(int) == 0),
            "n2",
        ]
    ).iloc[0]
    fips = d["y2_statefips"].str.zfill(2) + d["y2_countyfips"].str.zfill(3)
    keep = (
        (d["y2_statefips"].astype(int) <= 56)
        & (d["y2_countyfips"].astype(int) != 0)
        & (fips != BUTTE_COUNTY_FIPS)
    )
    irs = pd.Series(pd.to_numeric(d.loc[keep, "n2"]).values, index=fips[keep])

    m = flows[
        (flows["origin"].str[:5] == BUTTE_COUNTY_FIPS)
        & (flows["dest"].str[:5] != BUTTE_COUNTY_FIPS)
    ]
    mig = m.groupby(m["dest"].str[:5])["flow"].sum()
    cmp = pd.DataFrame({"migrate": mig.reindex(irs.index).fillna(0), "irs": irs})
    cmp["destination"] = cmp.index.map(names)
    cmp = cmp.rename_axis("fips").reset_index()
    return cmp.sort_values("irs", ascending=False), mig.sum(), total


# ----------------------------------------------------------------------------
# Plots
# ----------------------------------------------------------------------------

def _style(ax, grid_axis="x"):
    for side in ax.spines:
        ax.spines[side].set_visible(False)
    ax.tick_params(length=0, colors=MUTED, labelsize=10)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig, name, note):
    fig.text(0.01, -0.01, note, fontsize=8, color=MUTED, va="top")
    path = GRAPHS_MIGRATION / name
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved: {path}")


SOURCE = "Source: MIGRATE v1.0 (IPUMS NHGIS), authors' calculations. "


def plot_outcomes(rates: pd.DataFrame, year: int):
    series = [
        ("stayed_pct", "Same block group", NEUTRAL, INK),
        ("moved_in_county_pct", "Moved within county", BLUE, "white"),
        ("left_county_pct", "Left county", ORANGE, INK),
    ]
    fig, ax = plt.subplots(figsize=(9.5, 4.2))
    y = np.arange(len(rates))
    left = np.zeros(len(rates))
    for col, label, color, ink in series:
        v = rates[col].values
        ax.barh(y, v, left=left, height=0.6, color=color, label=label,
                edgecolor="white", linewidth=1.5)
        for yi, (l, w) in enumerate(zip(left, v)):
            if w >= 4:
                ax.text(l + w / 2, yi, f"{w:.0f}%", ha="center", va="center",
                        fontsize=9.5, color=ink)
        left += v
    ax.set_yticks(y, rates["zone"])
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xticks([])
    _style(ax)
    ax.tick_params(axis="y", colors=INK)
    ax.set_title(f"Where {year - 1} residents were living in {year}",
                 loc="left", fontsize=13, color=INK, pad=30)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncol=3, frameon=False,
              fontsize=10, handlelength=1, borderaxespad=0.3)
    _save(fig, f"migrate_outcomes_by_zone_{year}.png",
          SOURCE + "MIGRATE likely overstates how many Paradise residents stayed; see README.")


def plot_destinations(dest: pd.DataFrame, year: int, top_n: int = 12):
    inside = dest[dest["area"] == "Butte County"]
    outside = dest[dest["area"] != "Butte County"].head(top_n)
    fig, axes = plt.subplots(
        1, 2, figsize=(12, 5), sharex=True, gridspec_kw={"wspace": 0.45}
    )
    panels = [
        (axes[0], inside, "Within Butte County"),
        (axes[1], outside, f"Top {top_n} counties outside Butte"),
    ]
    for ax, d, title in panels:
        bars = ax.barh(d["destination"], d["flow"], height=0.62, color=BLUE)
        ax.bar_label(bars, [f"{f:,.0f}  ({p:.0f}%)" if p >= 0.95 else f"{f:,.0f}  (<1%)"
                            for f, p in zip(d["flow"], d["pct_of_movers"])],
                     padding=4, fontsize=9, color=INK)
        ax.set_ylim(top_n - 0.4, -0.6)
        ax.set_xticks([])
        _style(ax)
        ax.tick_params(axis="y", colors=INK)
        ax.set_title(title, loc="left", fontsize=11, color=INK)
    axes[0].set_xlim(0, dest["flow"].max() * 1.35)
    fig.suptitle(f"Destinations of people who left their Paradise block group, {year - 1}–{year}",
                 x=0.01, ha="left", fontsize=13, color=INK)
    _save(fig, f"migrate_paradise_destinations_{year}.png",
          SOURCE + "Estimated people and share of all Paradise movers. "
          "'Paradise' = moved to a different block group in Paradise.")


def plot_irs(cmp: pd.DataFrame, year: int):
    d = cmp[(cmp["irs"] > 0) & (cmp["migrate"] > 0)]
    rho = d["migrate"].corr(d["irs"], method="spearman")
    fig, ax = plt.subplots(figsize=(7, 6.2))
    lim = (min(d["irs"].min(), d["migrate"].min()) * 0.8,
           max(d["irs"].max(), d["migrate"].max()) * 1.3)
    ax.plot(lim, lim, color=MUTED, linewidth=1)
    ax.scatter(d["irs"], d["migrate"], s=55, color=BLUE, edgecolor="white",
               linewidth=1.2, zorder=3)
    # Label the six largest; points nearer the line get labels on the right
    top = d.nlargest(6, "irs").assign(ratio=lambda x: x["migrate"] / x["irs"])
    for i, (_, r) in enumerate(top.sort_values("ratio", ascending=False).iterrows()):
        dx, ha = (-8, "right") if i < 3 else (8, "left")
        ax.annotate(r["destination"], (r["irs"], r["migrate"]), xytext=(dx, 0),
                    textcoords="offset points", ha=ha, va="center", fontsize=9, color=INK)
    ax.set(xscale="log", yscale="log", xlim=lim, ylim=lim)
    _style(ax, "both")
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_locator(plt.FixedLocator([30, 100, 300, 1000]))
        axis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        axis.set_minor_locator(plt.NullLocator())
    ax.set_xlabel("IRS SOI, people on tax returns (log scale)", color=MUTED)
    ax.set_ylabel("MIGRATE, estimated people (log scale)", color=MUTED)
    ax.set_title(f"Butte County out-migration by destination county, {year - 1}–{year}",
                 loc="left", fontsize=12, color=INK)
    _save(fig, f"migrate_vs_irs_{year}.png",
          f"Line = equal counts. Spearman rank correlation {rho:.2f}, {len(d)} counties. "
          "Sources: MIGRATE v1.0 (IPUMS NHGIS); IRS SOI.")
    return rho


# ----------------------------------------------------------------------------

def main(years=None, force=False):
    available = sorted(
        int(m.group(1))
        for p in MIGRATE_RAW_DIR.glob("migrate_*.zip")
        if (m := re.fullmatch(r"migrate_(\d{4})\.zip", p.name))
    )
    years = years or available
    print(f"MIGRATE years: {years}")
    MIGRATE_DIR.mkdir(parents=True, exist_ok=True)
    names = load_county_names()

    all_rates, all_dest = [], []
    for year in years:
        flows, ca = extract_year(year, force)
        rates = outcome_rates(ca)
        dest = paradise_destinations(flows, names)
        all_rates.append(rates.assign(year=year))
        all_dest.append(dest.assign(year=year))

        print(f"\n=== {year - 1}->{year}: what happened to residents, by zone ===")
        print(rates.round(1).to_string(index=False))
        print("\nParadise movers by area:")
        print(dest.groupby("area")[["flow", "pct_of_movers"]].sum().round(1))
        print(dest.head(20).round(1).to_string(index=False))

        arrivals = flows[
            flows["dest"].str[:11].isin(PARADISE_TRACTS)
            & ~flows["origin"].str[:11].isin(PARADISE_TRACTS)
        ]["flow"].sum()
        print(f"\nArrivals to Paradise from elsewhere in US: {arrivals:,.0f}")
        o_chico = butte_zone(flows["origin"].str[:11]) == CHICO
        d_chico = butte_zone(flows["dest"].str[:11]) == CHICO
        print(f"Chico: {flows.loc[d_chico & ~o_chico, 'flow'].sum():,.0f} in, "
              f"{flows.loc[o_chico & ~d_chico, 'flow'].sum():,.0f} out")

        plot_outcomes(rates, year)
        plot_destinations(dest, year)
        irs = irs_comparison(flows, names, year)
        if irs is not None:
            cmp, mig_total, irs_total = irs
            rho = plot_irs(cmp, year)
            print(f"\nButte out-migrants: MIGRATE {mig_total:,.0f}, IRS {irs_total:,.0f}"
                  f"; Spearman {rho:.2f}")
            print(cmp.head(15).round(0).to_string(index=False))

    rates = pd.concat(all_rates)
    dest = pd.concat(all_dest)
    dest = dest[dest["flow"] >= MIN_FLOW]
    for df, name in [(rates, "migrate_outcomes_by_zone.csv"),
                     (dest, "migrate_paradise_destinations.csv")]:
        df[["year"] + [c for c in df if c != "year"]].round(1).to_csv(
            TABLES_DIR / name, index=False
        )
        print(f"Saved: {TABLES_DIR / name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MIGRATE block-group migration analysis")
    parser.add_argument("--years", type=int, nargs="+",
                        help="File years to process (default: every migrate_YYYY.zip present)")
    parser.add_argument("--force", action="store_true", help="Re-scan the national files")
    args = parser.parse_args()
    main(args.years, args.force)
