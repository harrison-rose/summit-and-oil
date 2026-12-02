"""Connect the pipeline to your Etsy shop (run once, and again if anything changes).

    python etsy_setup.py                  sign in, then find and save the shop's settings
    python etsy_setup.py --no-sign-in     find the settings again with the saved sign-in
    python etsy_setup.py --shipping 123 --processing 456 --partner 789
                                          choose a different profile or partner by its id

Needs ETSY_KEYSTRING and ETSY_SHARED_SECRET in .env (from your app at etsy.com/developers).
Saves the ids in config.toml [etsy.shop]; nothing is changed on Etsy.
"""
from __future__ import annotations

import argparse
import sys

from pipeline import load_config
from pipeline import etsy as E


def pick(items: list[dict], id_key: str, label, wanted: int | None, prefer=None) -> dict | None:
    if not items:
        return None
    if wanted:
        match = [i for i in items if int(i[id_key]) == wanted]
        if not match:
            raise E.EtsyError(f"no {id_key} {wanted} in this shop")
        return match[0]
    if prefer:
        for i in items:
            if prefer(i):
                return i
    return items[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-sign-in", action="store_true", help="use the saved sign-in")
    ap.add_argument("--shipping", type=int, help="shipping profile id to use")
    ap.add_argument("--processing", type=int, help="processing profile id to use")
    ap.add_argument("--partner", type=int, help="production partner id to use")
    ap.add_argument("--return-policy", type=int, help="return policy id to use")
    ap.add_argument("--category", type=int, help="seller category (taxonomy) id to use")
    args = ap.parse_args()
    cfg = load_config()
    print(E.NOTICE + "\n")
    try:
        E.app_keys()
        if not args.no_sign_in:
            E.sign_in(cfg)
            print("Signed in.")
        api = E.Etsy(cfg)
        print("Reading your shop's settings ...")
        s = E.find_shop_settings(api)
    except E.EtsyError as e:
        print(f"ERROR: {e}")
        return 1

    shop = s["shop"]
    print(f"\nShop: {shop['shop_name']} (id {shop['shop_id']}), currency {shop['currency'] or '?'}")
    problems = []
    if shop["currency"] and shop["currency"] != "GBP":
        problems.append(f"the shop's currency is {shop['currency']}, but the prices in config.toml are in pounds")

    def show(title, items, id_key, label):
        print(f"\n{title}:")
        for i in items:
            print(f"  {i[id_key]:>14}  {label(i)}")
        if not items:
            print("  (none)")

    ship_label = lambda i: i.get("title", "")  # noqa: E731
    proc_label = lambda i: (f"{i.get('readiness_state', '')}, {i.get('min_processing_time')}-"  # noqa: E731
                            f"{i.get('max_processing_time')} {i.get('processing_time_unit') or 'days'}")
    partner_label = lambda i: f"{i.get('partner_name', '')} {('(' + i['location'] + ')') if i.get('location') else ''}"  # noqa: E731
    show("Shipping profiles", s["shipping_profiles"], "shipping_profile_id", ship_label)
    show("Processing profiles", s["processing_profiles"], "readiness_state_id", proc_label)
    show("Production partners", s["production_partners"], "production_partner_id", partner_label)
    show("Return policies", s["return_policies"], "return_policy_id",
         lambda i: f"returns {'yes' if i.get('accepts_returns') else 'no'}, exchanges {'yes' if i.get('accepts_exchanges') else 'no'}")

    try:
        ship = pick(s["shipping_profiles"], "shipping_profile_id", ship_label, args.shipping)
        proc = pick(s["processing_profiles"], "readiness_state_id", proc_label, args.processing,
                    prefer=lambda i: i.get("readiness_state") == "made_to_order")
        partner = pick(s["production_partners"], "production_partner_id", partner_label, args.partner,
                       prefer=lambda i: "printshrimp" in str(i.get("partner_name", "")).lower())
        ret = pick(s["return_policies"], "return_policy_id", None, args.return_policy)
    except E.EtsyError as e:
        print(f"ERROR: {e}")
        return 1
    category = (args.category, f"id {args.category}") if args.category else E.find_print_category(s["taxonomy"])

    if ship is None:
        problems.append("no shipping profile: create one in Shop Manager > Settings > Delivery settings")
    if proc is None:
        problems.append("no processing profile: create one in Shop Manager > Settings > Delivery settings "
                        "(made to order, e.g. 1-2 days)")
    if partner is None:
        problems.append("no production partner: add PrintShrimp in Shop Manager > Settings > Production partners")
    elif "printshrimp" not in str(partner.get("partner_name", "")).lower():
        problems.append(f"the production partner '{partner.get('partner_name')}' is not PrintShrimp: check it")
    if category is None:
        problems.append("could not find the Art & Collectibles > Prints category: give one with --category")

    if ship is None or proc is None or category is None:
        print("\nNot saved yet:\n" + "\n".join(f"  - {p}" for p in problems) + "\nFix these on Etsy, then run:\n"
              "  python etsy_setup.py --no-sign-in")
        return 1
    values = {
        "shop_id": shop["shop_id"], "shop_name": shop["shop_name"],
        "shipping_profile_id": ship["shipping_profile_id"], "shipping_profile": ship_label(ship),
        "processing_profile_id": proc["readiness_state_id"], "processing_profile": proc_label(proc),
        "production_partner_id": partner["production_partner_id"] if partner else 0,
        "production_partner": partner.get("partner_name", "") if partner else "",
        "return_policy_id": ret["return_policy_id"] if ret else 0,
        "taxonomy_id": category[0], "category": category[1],
    }
    E.save_shop_section(values)
    print("\nSaved in config.toml [etsy.shop]:")
    for k in ("shipping_profile", "processing_profile", "production_partner", "category"):
        print(f"  {k.replace('_', ' ')}: {values[k] or '(none)'}")
    if problems:
        print("\nCheck:\n" + "\n".join(f"  - {p}" for p in problems))
    print("\nReady. Approve a listing on the review page to send it to Etsy as a draft.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
