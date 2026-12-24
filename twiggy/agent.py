"""A bounded, stateful tool-calling agent. Only an explicit affirmative turn can check out."""

import asyncio
import re
from collections import Counter

from mcp.server.fastmcp.exceptions import ToolError

from . import db
from . import language as lang
from .planner import suggest_search
from .tools import mcp

YES = re.compile(
    r"(?:yes(?: please| confirm| place (?:it|the order))?|confirm(?: order)?|haan(?: ji)?|ha(?:n|an)|ji haan|place (?:it|the order)|go ahead)[.! ]*"
)
NO = re.compile(r"(?:no|nope|stop|cancel|nahi|no thanks|never mind|nevermind)[.! ]*")
OPTIONS = ["Something spicy", "A mild meal", "Dessert under ₹200"]


def describe(cart):
    return ", ".join(f"{line['quantity']} × {line['dish']['name']}" for line in cart["items"])


class Genie:
    def __init__(self, emit):
        self.emit = emit

    async def call(self, name, **args):
        self.emit(
            "tool",
            {"name": name, "args": {k: v for k, v in args.items() if "confirmation" not in k}},
        )
        _, data = await mcp.call_tool(name, args)
        return data

    async def finish(self, kind, text, **payload):
        db.save_state(self.memory)
        for chunk in re.findall(r"\S+\s*", text):
            self.emit("delta", chunk)
            await asyncio.sleep(0.012)
        self.emit("result", {"kind": kind, **payload})

    async def preview(self, prefix=""):
        p = await self.call("preview_order")
        self.memory["pending"] = {"confirmation_id": p.pop("confirmation_id")}
        warning = (
            " This is over ₹2,000, so I’ll ask twice." if p["requires_second_confirmation"] else ""
        )
        return await self.finish(
            "preview",
            prefix
            + f"{describe(p)} from {p['restaurant']}. The total is ₹{p['total']:,}, delivered to {p['address']} in about {p['eta_minutes']} min.{warning} Place this order?",
            cart=p,
            choices=["Yes", "No"],
        )

    async def reply(self, raw):
        self.memory = db.state()
        with db.transaction() as conn:
            self.profile = db.profile(conn)
        try:
            await self.decide(lang.normalize(raw))
        except ToolError as e:
            reason = str(e).split(": ", 1)[-1]
            if len(reason) > 230:
                reason = "I couldn’t apply those limits. Try a different request."
            await self.finish("blocked", reason, choices=["View cart", "Clear cart"])

    async def decide(self, s):
        pending = self.memory.pop("pending", None)
        if YES.fullmatch(s):
            if not pending:
                return await self.finish(
                    "clarify",
                    "Which cart should I preview before you confirm?",
                    choices=["View cart"],
                )
            result = await self.call("place_order", **pending)
            if check := result.get("challenge"):
                self.memory["pending"] = {
                    **pending,
                    "second_confirmation_id": check["second_confirmation_id"],
                }
                return await self.finish(
                    "challenge",
                    f"One more check. This order costs ₹{check['total']:,}, above ₹2,000. Confirm this total and place the order?",
                    choices=["Yes", "No"],
                )
            order = result["order"]
            self.memory = {}
            return await self.finish(
                "placed",
                f"Order {order['order_id']} is in! I’ll keep you posted as {order['restaurant']} prepares it.",
                order=order,
            )
        if NO.fullmatch(s):
            return await self.finish(
                "declined",
                "No order placed. You can still edit your cart.",
                choices=["View cart", "Clear cart"],
            )
        if (
            re.search(r"\b(?:clear|empty|reset) (?:my |the )?(?:cart|basket|order)\b", s)
            or s == "start over"
        ):
            cart = await self.call("clear_cart")
            self.memory = {}
            return await self.finish(
                "cleared",
                "Your cart is empty. What would you like instead?",
                cart=cart,
                choices=OPTIONS,
            )
        if re.search(
            r"\b(?:track|status|where is|cancel (?:my |the )?(?:order|tg-)|my orders)\b", s
        ):
            oid = re.search(r"\btg-[a-f0-9]{12}\b", s)
            if not oid:
                orders = (await self.call("list_orders"))["result"]
                if not orders:
                    return await self.finish("empty", "You haven’t placed an order yet.")
                oid = orders[0]["order_id"]
            else:
                oid = oid[0].upper()
            order = await self.call(
                "cancel_order" if "cancel" in s else "track_order", order_id=oid
            )
            return await self.finish(
                "tracking",
                f"Order {oid} is {order['status'].replace('_', ' ').lower()}.",
                order=order,
            )

        cart = await self.call("view_cart")
        lines = cart["items"]
        offered = self.memory.pop("offered", [])
        if not lines and not offered:
            self.memory.pop("limits", None)
        if re.fullmatch(
            r"(?:view(?: my)? cart|show (?:my )?cart|preview(?: order)?|checkout|check out|place order|order now|cart)[.! ]*",
            s,
        ):
            if lines:
                return await self.preview()
            return await self.finish(
                "empty", "Your cart is empty. What would you like to eat?", choices=OPTIONS
            )

        option = re.fullmatch(
            r"(?:(?:add|take|pick|choose|order|i want) )?(?:the |option )?(first|second|third|fourth|[1-4])(?: one| option)?[.! ]*",
            s,
        )
        if offered and option:
            index = {"first": 1, "second": 2, "third": 3, "fourth": 4}.get(option[1], option[1])
            if int(index) > len(offered):
                return await self.finish("clarify", "Which of the listed dishes would you like?")
            did, portions = offered[int(index) - 1]
            s = f"add {did.lower()} for {portions}"
        edit_match = re.fullmatch(r"make (d\d{4}) (\d+)", s)
        if edit_match:
            s = f"make it {edit_match[2]} {edit_match[1]}"
        qty = lang.quantity(s)
        if qty is not None and not 1 <= qty <= 50:
            return await self.finish("clarify", "How many portions would you like, from 1 to 50?")
        if re.search(r"\b(usual|last time|reorder|order again|same as last)\b", s):
            orders = (await self.call("list_orders"))["result"]
            choices = [o["items"][0]["dish"]["id"] for o in orders if o["status"] != "CANCELLED"]
            if not choices:
                return await self.finish(
                    "clarify",
                    "There’s no past order to go on yet. What are you craving?",
                    choices=OPTIONS,
                )
            fav = Counter(choices).most_common(1)[0][0]
            s = f"add {fav.lower()}"

        swapping = bool(
            re.search(
                r"\b(swap|replace|instead|less spicy|milder|make it mild|change .* to something)\b",
                s,
            )
        )
        removing = bool(re.search(r"\b(remove|delete|drop)\b", s))
        changing = bool(
            re.search(
                r"\b(make (?:that|it)|change (?:that|it)|quantity|set to|kar do|double it)\b", s
            )
        ) or (qty and len(s.split()) <= 2 and not lang.extract(s).get("query"))
        if swapping or changing or removing:
            targets = [
                a
                for a in lines
                if a["dish"]["id"].lower() in s
                or set(re.findall(r"[a-z]+", a["dish"]["name"].lower())).intersection(s.split())
            ]
            if len(targets) != 1 and len(lines) == 1:
                targets = lines
            if len(targets) != 1:
                return await self.finish(
                    "clarify",
                    "Which dish do you mean?",
                    choices=[f"Make {x['dish']['id']} {qty}" for x in lines] if qty else OPTIONS,
                )
            target = targets[0]
            if not swapping:
                if "double it" in s:
                    qty = target["quantity"] * 2
                if not removing and not qty:
                    return await self.finish("clarify", "How many portions would you like?")
                updated = await self.call(
                    "update_cart",
                    dish_id=target["dish"]["id"],
                    quantity=0 if removing else qty,
                    max_total=self.memory.get("limits", {}).get("cap"),
                )
                if not updated["items"]:
                    return await self.finish(
                        "cleared", "Removed it. Your cart is empty.", cart=updated
                    )
                return await self.preview()
            if " for " in s:
                s = s.split(" for ", 1)[1]
            elif " with " in s:
                s = s.split(" with ", 1)[1]
            elif "spicy" in s or "mild" in s:
                s = "less spicy"
            qty = qty or target["quantity"]
        else:
            target = None

        p = self.profile
        filters = lang.extract(s)
        model_suggestion = False
        past = self.memory.get("limits", {})
        if "vegan" in s or re.search(
            r"allergic to (?:fish|sesame|mustard|celery)|(?:no |without )(?:onion|garlic|sesame)", s
        ):
            return await self.finish(
                "blocked",
                "The menu doesn’t verify that restriction. I won’t add an unverified dish.",
            )
        if re.search(r"\bfrom [a-z ]+\d+\b", s) and not re.search(
            r"R\d{3}", filters.get("query", "")
        ):
            return await self.finish(
                "unavailable",
                f"I can’t find that restaurant in {p.city}. Which other restaurant or cuisine should I try?",
                choices=OPTIONS,
            )
        if (
            not filters
            and lang.budget(s) is None
            and not re.search(
                r"\b(?:surprise|lunch|dinner|breakfast|snack|meal|anything|recommend|quick|cheap|fast|jaldi|khana|food)\b",
                s,
            )
        ):
            proposal = await suggest_search(s) if len(s.split()) >= 3 else None
            if not proposal:
                return await self.finish(
                    "clarify",
                    "What sounds good right now — something spicy, mild, or sweet?",
                    choices=OPTIONS,
                )
            filters = proposal
            model_suggestion = True
        if swapping and re.search("less spicy|mild", s):
            if target["dish"]["spice_level"] == 1:
                return await self.finish(
                    "clarify",
                    "That dish is already at the lowest spice level. Try another mild dish?",
                )
            filters["max_spice"] = target["dish"]["spice_level"] - 1
        if re.search(r"\b(?:quick|fast|jaldi)\b", s):
            filters.setdefault("max_eta", 30)
        explicit = lang.budget(s)
        cap = min(p.budget, explicit if explicit is not None else past.get("cap", p.budget))
        saved = {**past, "cap": cap}
        for key in ("veg", "diet", "exclude_allergens", "max_eta"):
            if key == "exclude_allergens":
                filters[key] = sorted(set(past.get(key, [])) | set(filters.get(key, [])))
            if key in filters:
                saved[key] = filters[key]
            elif key in saved:
                filters[key] = saved[key]
        if saved.get("diet") == "jain" or past.get("diet") == "jain":
            filters["diet"] = saved["diet"] = "jain"
        if past.get("veg") is True:
            filters["veg"] = saved["veg"] = True
        qty = qty or 1
        remaining = cap - cart["total"] + (target["subtotal"] if target else 0)
        if remaining < qty:
            return await self.finish(
                "blocked", f"That would exceed your ₹{cap:,} limit. No items were added."
            )
        filters["max_price"] = min(filters.get("max_price", remaining), remaining // qty)
        if lines and (not swapping or len(lines) > 1):
            filters["query"] = (cart["restaurant_id"] + " " + filters.get("query", "")).strip()
        result = await self.call("search_restaurants", **filters)
        words = re.sub(r"\bR\d{3}\b", "", filters.get("query", "")).lower().split()
        candidates = [
            (r, d)
            for r in result["restaurants"]
            for d in r["matches"]
            if (not target or d["id"] != target["dish"]["id"])
            and all(word in d["name"].lower() or word == d["id"].lower() for word in words)
        ]
        if not candidates:
            guard = " and ".join(
                [p.diet + " diet"]
                + [
                    f"no {x.replace('_', ' ')}"
                    for x in sorted(set(p.allergens + filters["exclude_allergens"]))
                ]
            )
            note = " Orders above ₹2,000 also need two confirmations." if qty >= 5 else ""
            return await self.finish(
                "unavailable",
                f"I couldn’t find a match in {p.city} for {qty} portion{'s' if qty > 1 else ''} within ₹{remaining:,} and your restrictions ({guard}).{note} Would you like a different dish?",
                choices=OPTIONS,
            )
        if "cheap" in s or "sasta" in s:
            candidates.sort(key=lambda pair: pair[1]["price"])
        elif re.search(r"\b(?:quick|fast|jaldi)\b", s):
            candidates.sort(key=lambda pair: pair[1]["eta_minutes"])
        else:
            candidates.sort(key=lambda x: (-x[1]["rating"], x[1]["eta_minutes"], x[1]["price"]))
        if model_suggestion or (
            re.search(
                r"\b(?:show|options|browse|list|suggest|recommendations|menu|what do you have)\b", s
            )
            and not swapping
        ):
            self.memory["limits"] = saved
            self.memory["offered"] = [[d["id"], qty] for _, d in candidates[:4]]
            return await self.finish(
                "options",
                "Here are some matches. Which one would you like?",
                suggestions=[
                    {**d, "restaurant": r["name"], "quantity": qty} for r, d in candidates[:4]
                ],
            )
        r, d = candidates[0]
        menu = await self.call("get_menu", restaurant_id=r["id"], query=d["id"])
        if not menu["is_open"] or not any(x["id"] == d["id"] for x in menu["dishes"]):
            return await self.finish(
                "unavailable", "That dish is no longer available. Try something else?"
            )
        await self.call(
            "add_to_cart",
            dish_id=d["id"],
            quantity=qty,
            restaurant_id=r["id"],
            replace_dish_id=target["dish"]["id"] if target else None,
            max_total=cap,
        )
        self.memory["limits"] = saved
        return await self.preview("I swapped it. " if swapping else "")
